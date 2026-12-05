# -*- coding: utf-8 -*-
"""删除操作审计：每一次 os.unlink / shutil.rmtree 都留一行账。

**为什么需要它。** 2026-10-30 四部 777~1036 页的作品在改名途中被静默删除，
`_logs` 里一个字都没有——事后只能靠 `backups/meta_*.db` 快照与
`_state/library_index.backup-*.json` 倒推，还得先怀疑"是不是根本没入库"。
有这本账，下次直接查到「哪一秒、哪个函数、删了什么、多少字节、成功没有」。

**为什么单独成文件。** 审计是横切关注点：业务（怎么删）与记账（留下证据）分开，
`services/manage.py` 才不会被顶过有效代码行预算，测试也能单独打桩审计路径。

**它是旁证，不是业务。** 写盘失败只记 warn，绝不改变删除本身的返回值——
审计出错导致"该删的没删"是更糟的故障。

格式：JSON Lines（一行一条），字段见 `record()`。目录删除会累计内部文件数与总字节，
因为「一键删除社团」删的是整棵目录，只记一个路径等于没记。
"""
import json
import os
import time
import traceback

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 审计文件路径。测试必须 monkeypatch 它（conftest 已自动重定向到 tmp）——
# 否则 800+ 个用例会往真实 _logs 里写几千行。
DELETE_FILE = os.path.join(APP_DIR, "_logs", "delete_audit.log")

# 栈帧里属于"审计链路自己"的函数名：找调用者时要跳过它们。
_SELF_FRAMES = frozenset({"_delete", "_delete_facts", "_audit_delete", "record", "facts"})


def facts(path):
    """删除**之前**的体积证据（删完就取不到了）。

    目录要递归累计：`api_delete_circle` 走的是 `shutil.rmtree(整个社团目录)`，
    只记一个路径无法判断到底少了多少作品、多少字节。
    """
    try:
        if os.path.isdir(path):
            n = total = 0
            for dirpath, _dirnames, filenames in os.walk(path):
                for f in filenames:
                    try:
                        total += os.stat(os.path.join(dirpath, f)).st_size
                        n += 1
                    except OSError:
                        continue
            return {"kind": "dir", "files": n, "size": total}
        if os.path.exists(path):
            return {"kind": "file", "files": 1, "size": os.stat(path).st_size}
    except OSError:
        return {"kind": "unreadable", "files": 0, "size": 0}
    return {"kind": "missing", "files": 0, "size": 0}


def caller():
    """审计里的「谁删的」：最近一层业务帧（跳过审计链路自己）。"""
    try:
        for fr in reversed(traceback.extract_stack()[:-1]):
            if os.path.basename(fr.filename) == "delete_audit.py":
                continue
            if fr.name in _SELF_FRAMES:
                continue
            return "%s:%s %s" % (os.path.basename(fr.filename), fr.lineno, fr.name)
    except Exception as e:                       # 栈都被打坏时审计也不能反过来炸业务
        return "caller-unavailable: %s" % type(e).__name__
    return ""


def record(path, info, ok):
    """写一行审计。任何异常只 warn，不抛出。"""
    import app
    rec = {
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "path": str(path),
        "kind": info.get("kind", "?"),
        "files": info.get("files", 0),
        "size": info.get("size", 0),
        "ok": bool(ok),
        "caller": caller(),
    }
    try:
        os.makedirs(os.path.dirname(DELETE_FILE), exist_ok=True)
        with open(DELETE_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception as e:
        try:
            app.log.warning("删除审计写盘失败（删除已按原结果返回）：%s", e)
        except Exception:
            return rec                            # 连 logger 都拿不到：静默放弃，但不影响删除
    return rec


def recent(limit=50):
    """读最近 N 条审计（新→旧）。测试与排障用。"""
    try:
        with open(DELETE_FILE, encoding="utf-8") as f:
            lines = [ln for ln in f if ln.strip()]
    except OSError:
        return []
    out = []
    for ln in reversed(lines[-max(1, int(limit)):]):
        try:
            out.append(json.loads(ln))
        except ValueError:
            continue
    return out
