# -*- coding: utf-8 -*-
"""爬虫端点（状态 / 启停 / 进度 / 清单 / 外接工具）的语义。

来由：`routes/crawl.py` 基线只有 **35%（13/37）**。任务引擎与状态存储各有测试，
但**这一层的"哪个任务、哪段日志、清单写到哪个文件"没有判据**——它错了的表现是
"点了开始没反应 / 停止停不下来 / 清单保存了但没生效"。

存活点集中在四处：
1. 三处"未知任务类型"的 `ok: False` 翻 `True`：未知 kind 回"成功"，前端以为起了任务；
2. 六个 `body.get(...) or 默认值`：写成 `and` 后 limit/tool/kind 全变 0/空串；
3. `_crawl_write_lists` 的 `kind == "jmdl"` 判反：直连清单写到普通清单文件上；
4. `_overlay_jobs` 的 `not running and not total`：写 `or` 后"没在跑但有总数"的任务
   不再被覆盖，进度条停在旧值。
"""
import os
import sys
import threading

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
from routes import crawl as rc  # noqa: E402

KINDS = ("wnacg", "jm", "jmdl", "nh", "nhdl", "eh")


def _client():
    return app.app.test_client()


def _snap(kind, **kw):
    base = {"kind": kind, "running": False, "pid": None, "startedAt": None,
            "total": 0, "done": 0, "failed": 0, "phase": "idle", "message": ""}
    base.update(kw)
    return base


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setitem(app.CFG, "token", "")
    lists = {k: str(tmp_path / ("list_%s.txt" % k)) for k in
             ("wnacg", "index", "jmdlT", "jmdlI", "nh", "nhdl", "eh", "ext")}
    st = {"written": [], "started": [], "cancelled": [], "cursor": {}, "since": []}

    monkeypatch.setattr(app, "_CRAWL_LOCK", threading.Lock())
    monkeypatch.setattr(app, "_CRAWL_KINDS",
                        {k: ("x.py", []) for k in KINDS + ("ext",)}, raising=False)
    monkeypatch.setattr(app, "_CRAWL_LOG_TAIL_LINES", 2)
    monkeypatch.setattr(app, "available_kinds", lambda: list(KINDS) + ["ext"])
    monkeypatch.setattr(app, "_crawl_task_snapshot", lambda k: _snap(k))
    monkeypatch.setattr(app, "crawl_run_status", lambda k, overlay=True: {"running": False})
    monkeypatch.setattr(app, "crawl_run_status_all", lambda: {"ok": True, "tasks": []})
    monkeypatch.setattr(app, "_crawl_log_file", lambda k: str(tmp_path / "crawl.log"))
    monkeypatch.setattr(app, "crawl_log_cursor", lambda k: st["cursor"].get(k))
    monkeypatch.setattr(app, "_crawl_log_since",
                        lambda start, path=None: st["since"].append(start) or
                        (["l1", "l2", "l3"], start + 3, 99))
    monkeypatch.setattr(app, "crawl_run_start",
                        lambda k, limit, strict, tool="":
                        st["started"].append((k, limit, strict, tool)) or {"ok": True})
    monkeypatch.setattr(app, "crawl_run_cancel",
                        lambda k: st["cancelled"].append(k) or {"ok": True})
    monkeypatch.setattr(app, "_crawl_write_list",
                        lambda path, lines: st["written"].append((path, list(lines))))
    for name, path in (("_CRAWL_LIST_WNACG", lists["wnacg"]),
                       ("_CRAWL_LIST_INDEX", lists["index"]),
                       ("_CRAWL_LIST_JMDL_T", lists["jmdlT"]),
                       ("_CRAWL_LIST_JMDL_I", lists["jmdlI"]),
                       ("_CRAWL_LIST_NH", lists["nh"]),
                       ("_CRAWL_LIST_NHDL", lists["nhdl"]),
                       ("_CRAWL_LIST_EH", lists["eh"]),
                       ("_CRAWL_LIST_EXT", lists["ext"])):
        monkeypatch.setattr(app, name, path, raising=False)
    return {"st": st, "lists": lists, "tmp": tmp_path}


# ---------------- 状态 ----------------

def test_status_shape(env):
    body = _client().get("/api/crawl/status").get_json()

    assert body["ok"] is True and len(body["tasks"]) == len(KINDS), body
    assert body["running"] is False and body["kind"] is None, body
    assert body["pid"] is None and body["total"] == 0, body


def test_status_reports_running_task(env, monkeypatch):
    """有任务在跑时 `kind` 要给前端（否则状态条不知道该显示哪个）。"""
    monkeypatch.setattr(app, "_crawl_task_snapshot",
                        lambda k: _snap(k, running=(k == "jm"), total=5, done=2))

    body = _client().get("/api/crawl/status").get_json()

    assert body["running"] is True and body["kind"] == "jm", body
    assert body["total"] == 5 and body["done"] == 2, body


def test_status_without_task_returns_empty_log(env, monkeypatch):
    """任务没在跑（cursor 为 None）→ 不回传任何日志行，前端据此清除日志区。"""
    monkeypatch.setattr(app, "crawl_log_cursor", lambda k: None)

    body = _client().get("/api/crawl/status").get_json()

    assert body["logLines"] == [] and body["logCursor"] == 0 and body["logSize"] == 0, body
    assert body["logKind"] == "wnacg", body


def test_status_incremental_since(env, monkeypatch):
    monkeypatch.setattr(app, "crawl_log_cursor", lambda k: 10)
    monkeypatch.setattr(app, "_crawl_log_since",
                        lambda start, path=None: (["x"], start + 1, 11))

    body = _client().get("/api/crawl/status?since=40").get_json()

    assert body["logLines"] == ["x"] and body["logCursor"] == 41, body
    assert body["logSize"] == 11, body


def test_status_since_never_before_task_start(env, monkeypatch):
    """`since` 小于本次起点时要从**起点**读（否则会把上一次任务的日志翻出来）。"""
    seen = []
    monkeypatch.setattr(app, "crawl_log_cursor", lambda k: 100)
    monkeypatch.setattr(app, "_crawl_log_since",
                        lambda start, path=None: seen.append(start) or ([], start, 0))

    _client().get("/api/crawl/status?since=5")

    assert seen == [100], seen


def test_status_first_round_tails_lines(env, monkeypatch):
    """首轮（since<0）只回尾部 N 行（`_CRAWL_LOG_TAIL_LINES`），不能把整份日志塞回去。"""
    monkeypatch.setattr(app, "crawl_log_cursor", lambda k: 0)

    body = _client().get("/api/crawl/status").get_json()

    assert body["logTail"] == ["l2", "l3"] and body["logLines"] == ["l2", "l3"], body


def test_status_log_kind_falls_back_to_wnacg(env, monkeypatch):
    monkeypatch.setattr(app, "crawl_log_cursor", lambda k: None)

    body = _client().get("/api/crawl/status?kind=瞎写").get_json()

    assert body["logKind"] == "wnacg", body


# ---------------- 启动 ----------------

def test_start_rejects_unknown_kind(env):
    r = _client().post("/api/crawl/start", json={"kind": "不存在"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert env["st"]["started"] == [], env["st"]


def test_start_rejects_unavailable_kind(env, monkeypatch):
    """发行版没带该站点适配 → 400 并说清"未包含"（别让它跑到一半报 No module）。"""
    monkeypatch.setattr(app, "available_kinds", lambda: ["wnacg"])

    r = _client().post("/api/crawl/start", json={"kind": "jm"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert "未包含" in body["message"], body


def test_start_forwards_limit_and_tool(env):
    """`limit` / `tool` 的 `or 0` 写成 `and` 后：给了 5 条变 0 条、指定下载器变空。"""
    _client().post("/api/crawl/start",
                   json={"kind": "ext", "limit": 5, "tool": "aria2", "strict": True})

    assert env["st"]["started"] == [("ext", 5, True, "aria2")], env["st"]["started"]


def test_start_bad_limit_falls_back_to_zero(env):
    _client().post("/api/crawl/start", json={"kind": "wnacg", "limit": "很多"})

    assert env["st"]["started"][0][1] == 0, env["st"]["started"]


def test_start_failure_returns_400(env, monkeypatch):
    monkeypatch.setattr(app, "crawl_run_start",
                        lambda *a, **k: {"ok": False, "message": "已经在跑"})

    r = _client().post("/api/crawl/start", json={"kind": "wnacg"})

    assert r.status_code == 400 and r.get_json()["ok"] is False, r.get_json()


def test_start_writes_jmdl_dual_lists(env):
    """jmdl 独占两份清单（词条 / 车号）；判反了会把车号写进词条文件。"""
    _client().post("/api/crawl/start",
                   json={"kind": "jmdl", "entries": ["a"], "jmEntries": ["1", "2"]})

    assert env["st"]["written"] == [(env["lists"]["jmdlT"], ["a"]),
                                    (env["lists"]["jmdlI"], ["1", "2"])], env["st"]["written"]


def test_start_writes_single_list_for_normal_kind(env):
    _client().post("/api/crawl/start", json={"kind": "nh", "entries": ["x"]})

    assert env["st"]["written"] == [(env["lists"]["nh"], ["x"])], env["st"]["written"]


def test_start_ignores_non_list_entries(env):
    _client().post("/api/crawl/start", json={"kind": "wnacg", "entries": "不是数组"})

    assert env["st"]["written"] == [], env["st"]["written"]


@pytest.mark.parametrize("path", ["/api/crawl/start", "/api/crawl/stop", "/api/crawl/list"])
def test_post_without_body_returns_json(env, path):
    """去掉 `get_json(silent=True)` 的 silent：无 body 的 POST 抛 415 的 HTML 页，
    前端 `r.json()` 当场解析失败（点了按钮只看到"操作失败"）。"""
    r = _client().post(path)

    body = r.get_json()
    assert body is not None and body["ok"] is True, (path, r.status_code, r.data[:80])


# ---------------- 停止 ----------------

def test_stop_rejects_unknown_kind(env):
    r = _client().post("/api/crawl/stop", json={"kind": "不存在"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)
    assert env["st"]["cancelled"] == [], env["st"]


def test_stop_forwards_kind(env):
    body = _client().post("/api/crawl/stop", json={"kind": "jm"}).get_json()

    assert body["ok"] is True and env["st"]["cancelled"] == ["jm"], (body, env["st"])


def test_stop_failure_returns_400(env, monkeypatch):
    monkeypatch.setattr(app, "crawl_run_cancel", lambda k: {"ok": False})

    r = _client().post("/api/crawl/stop", json={"kind": "wnacg"})

    assert r.status_code == 400, r.status_code


# ---------------- 进度 ----------------

def test_job_all_uses_compact_status(env):
    body = _client().get("/api/crawl/job?all=1").get_json()

    assert body == {"ok": True, "tasks": []}, body


def test_job_rejects_unknown_kind(env):
    r = _client().get("/api/crawl/job?kind=瞎写")

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)


def test_job_defaults_to_wnacg(env, monkeypatch):
    """不传 kind 时默认 wnacg（写成 `and` 会传空串 → 400）。"""
    seen = []
    monkeypatch.setattr(app, "crawl_run_status", lambda k, overlay=True: seen.append(k) or {})

    _client().get("/api/crawl/job")

    assert seen == ["wnacg"], seen


# ---------------- 任务快照叠加 ----------------

def test_overlay_updates_running_task(env, monkeypatch):
    """`not running and not total` 写成 `or`：running=True 但 total=0 的任务不再被更新，
    进度条一直显示"未开始"。"""
    monkeypatch.setattr(app, "crawl_run_status",
                        lambda k, overlay=True: {"running": True, "total": 0, "done": 0})
    tasks = [_snap("wnacg")]

    rc._overlay_jobs(tasks)

    assert tasks[0]["running"] is True and tasks[0]["phase"] == "idle", tasks


def test_overlay_keeps_checkpoint_for_untouched_task(env, monkeypatch):
    """本进程没跑过的任务保留断点计数（done/failed 不能被清成 0）。"""
    monkeypatch.setattr(app, "crawl_run_status",
                        lambda k, overlay=True: {"running": False, "total": 0})
    tasks = [_snap("wnacg", done=7, failed=2)]

    rc._overlay_jobs(tasks)

    assert tasks[0]["done"] == 7 and tasks[0]["failed"] == 2, tasks


def test_overlay_asks_status_without_items(env, monkeypatch):
    """叠加只要轻量状态（第二个参数 False）：带 items 会给每个任务都去查作品卡片，
    六任务轮询一秒一次，等于每秒跑一遍全库。"""
    seen = []
    monkeypatch.setattr(app, "crawl_run_status",
                        lambda k, overlay=True: seen.append((k, overlay)) or
                        {"running": False, "total": 0})

    rc._overlay_jobs([_snap("wnacg"), _snap("jm")])

    assert seen == [("wnacg", False), ("jm", False)], seen


def test_overlay_copies_progress_fields(env, monkeypatch):
    monkeypatch.setattr(app, "crawl_run_status", lambda k, overlay=True: {
        "running": True, "started": 1700000000.0, "total": 9, "done": 4, "failed": 1,
        "phase": "download", "message": "下载中", "rev": 3})
    tasks = [_snap("jm")]

    rc._overlay_jobs(tasks)

    t = tasks[0]
    assert (t["total"], t["done"], t["failed"]) == (9, 4, 1), t
    assert t["phase"] == "download" and t["message"] == "下载中" and t["jobRev"] == 3, t
    assert t["startedAt"] == 1700000000.0 and t["pid"] is None, t


# ---------------- 清单 ----------------

def test_list_get_reads_each_file(env):
    with open(env["lists"]["wnacg"], "w", encoding="utf-8") as f:
        f.write("A\nB\n")
    with open(env["lists"]["ext"], "w", encoding="utf-8") as f:
        f.write("C\n")

    body = _client().get("/api/crawl/list").get_json()

    assert body["ok"] is True and body["wnacg"] == "A\nB\n", body
    assert body["ext"] == "C\n" and body["jm"] == "", body


def test_list_get_missing_file_is_empty(env):
    body = _client().get("/api/crawl/list").get_json()

    assert body["ok"] is True and body["wnacg"] == "", body


def test_list_post_writes_only_given_keys(env):
    """只写请求里出现的键（把没出现的键也写一遍会把用户的清单清空）。"""
    body = _client().post("/api/crawl/list", json={"wnacg": "A\nB"}).get_json()

    assert body["ok"] is True and body["message"] == "清单已保存", body
    assert env["st"]["written"] == [(env["lists"]["wnacg"], ["A", "B"])], env["st"]["written"]


def test_list_post_maps_aliases_to_same_file(env):
    """index / jm 两个键等价，都写共享清单（jm 只是兼容镜像）。"""
    _client().post("/api/crawl/list", json={"jm": "X"})

    assert env["st"]["written"] == [(env["lists"]["index"], ["X"])], env["st"]["written"]


def test_list_post_failure_is_500(env, monkeypatch):
    def boom(*a, **k):
        raise OSError("盘满")

    monkeypatch.setattr(app, "_crawl_write_list", boom)

    r = _client().post("/api/crawl/list", json={"wnacg": "A"})

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert "保存失败" in body["message"], body


# ---------------- 外接下载器 ----------------

def test_ext_tools_lists_names_and_timeout(env, monkeypatch):
    from services import crawl_fetch as cf
    monkeypatch.setattr(cf, "ext_tools", lambda: [{"name": "aria2", "timeout": 300},
                                                {"name": "idm"}])

    body = _client().get("/api/crawl/ext/tools").get_json()

    assert body["ok"] is True, body
    assert body["tools"] == [{"name": "aria2", "timeout": 300},
                             {"name": "idm", "timeout": 0}], body


# ---------------- ROUTES ----------------

def test_routes_table(env):
    flags = {(m, rule): is_mut for m, rule, _fn, is_mut in rc.ROUTES}

    assert flags == {
        ("get", "/api/crawl/status"): False,
        ("get", "/api/crawl/job"): False,
        ("post", "/api/crawl/start"): False,
        ("post", "/api/crawl/stop"): False,
        ("get", "/api/crawl/list"): False,
        ("post", "/api/crawl/list"): False,
        ("get", "/api/crawl/ext/tools"): False,
    }, flags
