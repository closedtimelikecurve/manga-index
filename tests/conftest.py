# -*- coding: utf-8 -*-
"""公共测试隔离：任何测试都不得写穿真实 config.json 与 _app/meta.db。

1) config.json：save_config(CFG) 按 common.CONFIG_FILE 定位写盘；解散社团、画师映射
   登记等接口会把整个 CFG 全量落盘——若不隔离，测试里 monkeypatch 进 CFG 的
   token=""/测试根目录会写进真实 config.json（2026-09-13 曾因此清空线上 token，
   远程令牌被迫轮换、手机端集体掉线）。
2) meta.db（3.0 元数据层）：扫描同步/评分/收藏/阅读状态等都会写 _app/meta.db——
   每个测试把 DB_PATH 指到自己的临时目录并重开连接，绝不触碰真实元数据库。
"""
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import common  # noqa: E402
import meta_store  # noqa: E402

import time as _time


@pytest.fixture()
def pick_site():
    """需要站点适配才成立的用例（人工换源走的是各站点自己的下载器）。

    公开版只随附 JM 直连，其余站点在服务层就被挡住——缺适配时跳过，不是失败。
    """
    from services import crawl_probe_sites as sites
    if not sites.site_available("wnacg"):
        pytest.skip("wnacg 适配未随发行版提供（公开版只有 JM 直连）")


def wait_rescan_quiet(timeout=15):
    """3.3.0 SWR：等待后台重扫线程静默（pending 清零且 stale 清除）。
    断言"重扫完成后"的状态（删除已消失、旧 key 已迁移…）之前必须调用，
    否则读到的可能是尚未刷新的 stale 缓存。"""
    import app as _app
    deadline = _time.time() + timeout
    while _time.time() < deadline:
        if not _app.state.rescan.get("pending") and not _app.state.lib.get("stale"):
            return True
        _time.sleep(0.02)
    return False


def wait_reconcile_quiet(timeout=10):
    """等后台归位线程静默。

    它会**真搬目录**：线程若跨到下一个用例才落地，搬的就是下一个用例的临时库
    （实测全量偶发 sqlite `access violation`，重跑即恢复——正是这种跨测试残留）。
    与 `wait_rescan_quiet` 同思路：换库之前必须等它收尾。
    """
    import app as _app
    deadline = _time.time() + timeout
    while _time.time() < deadline:
        if not _app.state.reconcile["running"] and not _app.state.reconcile["pending"]:
            return True
        _time.sleep(0.02)
    return False


# 分层：按**实测耗时**自动打 slow 标（2026-10-30 全量 65s 的实测结果）。
# 为什么不逐个文件写 `pytestmark`：90 多个文件头顶加一行，改起来难看也容易漏；
# 这里集中登记，跑一次 --durations 就知道该往名单里加谁。
SLOW_FILES = {
    "test_crawl_run.py",         # 7 个用例 ×4.4s ≈ 31s，占全量一半
    "test_crawl_eh.py",          # 整本下载链路，3.4s
    "test_artist_follow.py",     # 阅读统计聚合，3.4s
    "test_engineering_rules.py",  # 会真跑一遍 quality_gate，1.8s
    "test_crawl_ext.py",         # 子进程超时，1.0s
    "test_mutate_tool.py",       # 每条都真起 pytest 子进程验基线/并发/pyc，5.5s
}


def pytest_collection_modifyitems(config, items):
    """给慢文件打 slow 标：`pytest -m "not slow"` 就能只跑快的那一批。"""
    for item in items:
        fname = item.nodeid.split("::")[0].replace("\\", "/").rsplit("/", 1)[-1]
        if fname in SLOW_FILES:
            item.add_marker(pytest.mark.slow)


def _stub_crawler_paths(tmp_path, monkeypatch):
    """爬虫日志/state/收件箱路径桩：导入时绑定的真实绝对路径必须重定向，否则写穿真实文件。
    公开发行树没有 wnacg 栈（只带 crawl_jm_direct）→ 条件导入，两树通用。
    注意：本函数是普通函数，由 _isolate_config_file（autouse）调用——fixture 装饰器
    必须挂在 _isolate_config_file 上（2026-10-28 事故：装饰器被本函数截走，隔离失效，
    测试别名写穿了真实 meta.db）。"""
    monkeypatch.setattr(common, "CRAWL_LOG_FILE", str(tmp_path / "crawl_log.txt"))
    monkeypatch.setattr(common, "_crawl_log_fp", None)
    try:
        from crawlers import crawl_wnacg as _cw      # 脚本已收进 crawlers/ 包
        from crawlers import wnacg_base as _wb
    except ImportError:
        return
    monkeypatch.setattr(_wb, "LOG_FILE", str(tmp_path / "crawl_log.txt"))
    monkeypatch.setattr(_wb, "STATE_FILE", str(tmp_path / "crawl_state.json"))
    monkeypatch.setattr(_cw, "LOG_FILE", str(tmp_path / "crawl_log.txt"))
    monkeypatch.setattr(_cw, "STATE_FILE", str(tmp_path / "crawl_state.json"))
    monkeypatch.setattr(_cw, "STAGING_DIR", str(tmp_path / "_inbox"))


def _stub_reconcile(tmp_path, monkeypatch):
    """扫描后的自动归位必须隔离：它会**真搬目录**。

    既有 800+ 用例里的扫描都是"造个目录然后断言扫描结果"，默认打开会让它们被悄悄搬走；
    而判定依赖 meta.db 里的画师映射，跨用例残留会让同一个用例时红时绿。所以默认关，
    要测归位的用例自己 monkeypatch 打开。留痕文件同理必须重定向，否则每个用例都往真实
    `_state/reconcile_history.jsonl` 追加。
    """
    import app as _app_mod
    from services import reconcile as _reconcile
    monkeypatch.setitem(_app_mod.CFG, "auto_reconcile", False)
    monkeypatch.setattr(_reconcile, "TRACE_FILE", str(tmp_path / "reconcile_history.jsonl"))


def _stub_lib_root(tmp_path, monkeypatch):
    """文库根指到**空目录**。

    不隔离时，没有自己 `lib_env` 的用例（`/cover`、`/api/*` 那几条）会去扫**真实文库**：
    库越大越慢（实测 2404 部作品时，一条只发个 `GET /cover` 的用例要 1.15 秒，其中
    1.1 秒在扫真库），而且读的是用户真实数据。用户库一直在长，测试就一直在变慢——
    这正是"越跑越慢"的主因。空根目录扫起来接近 0；自己设 root 的用例照旧覆盖这里。
    """
    import app as _app_mod
    root = tmp_path / "lib_root"
    root.mkdir(exist_ok=True)
    monkeypatch.setitem(_app_mod.CFG, "root", str(root))
    # 快速启动快照同样要隔离：_do_scan 每轮都会落盘，不重定向就会把测试库写进
    # 用户真实 _state/；reset() 清掉进程内恢复标记，避免跨用例带着上一个库的指纹。
    monkeypatch.setattr(_app_mod, "SNAPSHOT_FILE", str(tmp_path / "library_snapshot.json"))
    # 增量索引同理（3.8.0 补）：它记的是**每个社团的「最近入库」记账**，被测试写穿一次，
    # 真实 747 个社团的排序记账就变成测试库的一条记录（2026-11-11 实际发生过）。
    monkeypatch.setattr(_app_mod, "INDEX_FILE", str(tmp_path / "library_index.json"))
    from services import boot_cache
    boot_cache.reset()


@pytest.fixture(autouse=True)
def _isolate_config_file(tmp_path, monkeypatch):
    """把 save_config 写盘目标与元数据库都重定向到本测试的临时目录。"""
    # 3.3.0 SWR：上一个测试可能留下仍在跑的后台重扫线程（扫的是上一个测试的
    # 临时根目录），先等它结束再换状态，否则它会把本测试刚扫好的 LIB 覆盖掉
    wait_rescan_quiet()
    wait_reconcile_quiet()          # 后台归位会搬目录，跨测试残留必须也等掉
    monkeypatch.setattr(common, "CONFIG_FILE", str(tmp_path / "config.json"))
    monkeypatch.setattr(meta_store, "DB_PATH", str(tmp_path / "meta.db"))
    monkeypatch.setattr(meta_store, "BACKUP_DIR", str(tmp_path / "backups"))
    # crawl_wnacg 的日志/state/收件箱路径是**导入时绑定**的真实绝对路径，
    # 任何调用其 log()/purge_parts()/download_one() 的测试都会写穿真实
    # crawl_log.txt 与 _inbox（用户报障"没启动任务日志也在跳"的根因：
    # test_crawl_resume 的 purge_parts 测试每轮往真实日志写"清理下载半成品"）。
    # 这里统一兜底打桩；_crawl_log_fp 必须一起清（模块级缓存的旧句柄会继续写旧文件）。
    # log 实现已下沉 common.crawl_log（读 common 的全局）——打桩改打 common；
    # wnacg_base/crawl_wnacg 的同名再导出不再被 log() 读，但 STATE_FILE/STAGING_DIR
    # 等路径仍被各自代码直读，照旧打桩。
    # 公开发行树没有 wnacg 栈（只带 crawl_jm_direct）→ 条件导入，两树通用。
    _stub_crawler_paths(tmp_path, monkeypatch)
    # 删除审计也要隔离。`_delete` 每次落一行到 _logs/delete_audit.log，
    # 不重定向的话 800+ 个用例会往**真实**日志写几千行（且污染排障时真正要看的那份）。
    from services import delete_audit as _del_audit
    monkeypatch.setattr(_del_audit, "DELETE_FILE", str(tmp_path / "delete_audit.log"))
    # 收件箱目录 = APP_DIR/_inbox（程序目录内部）。不隔离的话，解散社团/无词条归档
    # 会把作品搬进真实的 _app/_inbox，_inbox_sync 也会去扫真实目录——必须重定向。
    # 只重定向 _inbox_dir()，**不动 APP_DIR**：APP_DIR 还承载着 VERSION/app.py 等
    # 关键文件的定位（面板自重启的 mtime 判据就靠它），改了会让 test_panel_restart 全红。
    import app as _app_mod
    monkeypatch.setattr(_app_mod, "_inbox_dir", lambda: str(tmp_path / "_app" / "_inbox"))
    _stub_lib_root(tmp_path, monkeypatch)
    _app_mod.state.unfiled_paths.clear()
    _stub_reconcile(tmp_path, monkeypatch)
    meta_store.close()          # 弃用上一测试的连接/缓存，路径变更后按新路径重开
    # app 导入时 `_reload_originals()` 读的是**真实** config + meta.db 原作别名，
    # 会把用户自己登记的别名带进解析映射（用户在 10-17 晚集中登记 21 条别名后，
    # test_parsing / test_immediacy 立刻变红——不是它们回归，是测试吃了真实数据）。
    # 统一重置为**纯内置名单**；别名缓存刚被 close() 清空，测试要别名就自己登记。
    _built = _app_mod._dp.load_originals(None)
    monkeypatch.setattr(_app_mod.state, "originals", _built[0])
    monkeypatch.setattr(_app_mod.state, "norm_to_canon", dict(_built[1]))
    monkeypatch.setattr(_app_mod._dp, "NORM_TO_CANON", dict(_built[1]))
    yield
    # monkeypatch 撤销发生在 fixture 返回之后，此前必须再等一次后台重扫
    # 收尾——否则线程会在路径已被改回真实 meta.db / library_index.json 时才落盘。
    # （_do_scan 的 ctx 校验是最后一道闸，这里只是把窗口缩到最小。）
    wait_rescan_quiet()
    wait_reconcile_quiet()          # 同上——归位线程晚到会把临时库搬走
    meta_store.close()


class LibraryGuard:
    """文库文件清单守卫：破坏性操作之后，**消失的路径必须被显式声明**。

    为什么需要它：2026-10-30 四部 777~1036 页的作品在改名途中被删掉，813 个用例
    全部通过——因为所有断言都在比对"提示文案对不对"，没有一个在问"文件还在不在"。
    把修复回滚成事故代码重跑，依旧 809 passed。缺的不是覆盖率，是这条不变量。

    它只做一件事：操作前后各拍一次 `{相对路径: 字节数}`，差集里凡是没声明过的消失
    → 直接 FAIL。**不依赖代码是否走了 `_delete`**，也不依赖你事先想到"大小写"这个点。

    用法：

        def test_something(lib_env, library_guard):
            g = library_guard()                  # 此刻拍快照
            ...做破坏性操作...
            g.expect_rename("社A/旧名.zip", "社A/新名.zip")
            g.expect_delete("社B/确实要删的.zip")
            g.check()                            # 没声明的消失 → 断言失败

    也可以只写 `library_guard()` 不声明任何东西（= 一个都不许少），
    让它留到 fixture teardown 自动 check。
    """

    def __init__(self, root):
        self.root = os.path.abspath(str(root))
        self.before = self._snapshot()
        self.allowed = set()
        self.checked = False

    def _snapshot(self):
        out = {}
        if not os.path.isdir(self.root):
            return out
        for dirpath, _dirnames, filenames in os.walk(self.root):
            for f in filenames:
                p = os.path.join(dirpath, f)
                try:
                    out[os.path.relpath(p, self.root)] = os.stat(p).st_size
                except OSError:
                    continue
        return out

    def _rel(self, name):
        """接受绝对路径、相对路径，或"只给文件名"（在快照里唯一定位）。"""
        p = os.path.abspath(str(name))
        if p.startswith(self.root):
            return os.path.relpath(p, self.root)
        hits = [k for k in self.before if os.path.basename(k) == str(name)]
        return hits[0] if len(hits) == 1 else str(name)

    def expect_delete(self, *names):
        """声明这些文件会被删掉（相对文库根 / 绝对路径 / 唯一文件名）。"""
        for n in names:
            self.allowed.add(self._rel(n))
        return self

    def expect_rename(self, old, new=""):
        """声明这是改名：旧路径允许消失（new 只用于失败信息，不参与判定）。"""
        self.allowed.add(self._rel(old))
        return self

    def expect_any_gone(self):
        """放弃本次守卫（"这一段有批量删除，我不逐条声明"）。显式放弃，不是默认放行。"""
        self.allowed |= set(self.before)
        return self

    def check(self):
        self.checked = True          # 先标记：断言失败也不要在 teardown 再报一遍
        after = self._snapshot()
        gone = set(self.before) - set(after)
        unexpected = sorted(gone - self.allowed)
        assert not unexpected, (
            "破坏性操作后有文件消失，但没有声明：\n  " + "\n  ".join(unexpected)
            + "\n（消失 %d 个，已声明 %d 个。若确实是预期删除，用 guard.expect_delete(...) 声明）"
            % (len(gone), len(self.allowed)))
        return self


@pytest.fixture()
def library_guard():
    """见 `LibraryGuard`。返回一个 make(root=None) 函数，teardown 时自动 check。

    root 默认取 `app.CFG["root"]`——**必须在测试把 CFG 切到临时根之后**再调用
    （即把 `library_guard` 参数写在 `lib_env` / `env` 之后），否则会去拍真实文库。
    """
    import app as _app_mod
    guards = []

    def _make(root=None):
        g = LibraryGuard(root if root is not None else _app_mod.CFG.get("root", ""))
        guards.append(g)
        return g

    yield _make
    for g in guards:
        if not g.checked:
            g.check()
