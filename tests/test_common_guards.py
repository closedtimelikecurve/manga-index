# -*- coding: utf-8 -*-
"""`common.py`（配置解析 / 日志 / 落位名工具）的判据。

来由：基线只有 **10%（5/48）**。这是全项目的底层工具——配置解析错了就是"config.json
里写了不生效"，落位名工具错了就是"同一社团建出两个只差一个符号的目录"。

存活点集中在四块：
1. `load_config` 的默认值与 `_apply_*` 白名单（漏一项 = 该项配置静默失效）；
3. `save_config` 的原子写与 `ensure_ascii`（中文被转义后人工改配置看不懂）；
4. `unique_path` / `clean_term` / `existing_archive_dir`（落位与查重）。
"""
import json
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import common  # noqa: E402


@pytest.fixture()
def cfg(tmpenv=None):
    """一份干净的默认配置（不读用户 config.json）。"""
    return common.load_config()


# ---------------- 基础纪律 ----------------

def test_bytecode_writing_is_disabled():
    """`sys.dont_write_bytecode = True`：仓库里不留 `__pycache__`（变异器删 .pyc 的前提）。"""
    assert common.sys.dont_write_bytecode is True


def test_ensure_dir_is_idempotent(tmp_path):
    """目录已存在是常态（第二次导入就是）——`exist_ok` 翻 False 会直接抛。"""
    d = tmp_path / "a" / "b"

    common.ensure_dir(str(d))
    common.ensure_dir(str(d))

    assert d.is_dir()


# ---------------- 配置默认值 ----------------

def test_defaults_present(tmp_path, monkeypatch):
    """磁盘上没有 config.json 时这套默认值必须齐（缺一项就是 KeyError 或静默 None）。"""
    monkeypatch.setattr(common, "CONFIG_FILE", str(tmp_path / "不存在.json"))

    cfg = common.load_config()

    assert "no_browser" not in cfg, cfg
    assert cfg["auto_reconcile"] is True, cfg
    assert cfg["thumb_max_bytes"] == 200 * 1024 * 1024, cfg
    assert cfg["ext_downloaders"] == [] and cfg["ignore_files"] == [], cfg


def test_broken_config_falls_back_to_defaults(tmp_path, monkeypatch):
    p = tmp_path / "config.json"
    p.write_text("{ 不是合法 json", encoding="utf-8")
    monkeypatch.setattr(common, "CONFIG_FILE", str(p))

    cfg = common.load_config()

    assert cfg["port"] == 8765 and cfg["auto_reconcile"] is True, cfg

def test_apply_scalars_whitelist(tmp_path, monkeypatch):
    """白名单里的键才覆盖；空串/None 不覆盖（否则一次空提交会清掉已有配置）。"""
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"root": "/new", "name": "", "pair_url": "https://x",
                             "token": None}), encoding="utf-8")
    monkeypatch.setattr(common, "CONFIG_FILE", str(p))

    cfg = common.load_config()

    assert cfg["root"] == "/new" and cfg["pair_url"] == "https://x", cfg
    assert cfg["name"] != "" and cfg["token"] is None or cfg["token"] == "", cfg


def test_apply_lists_rejects_non_list(tmp_path, monkeypatch):
    p = tmp_path / "config.json"
    p.write_text(json.dumps({"originals": "不是数组", "ignore_files": ["a", " ", "b"]}),
                 encoding="utf-8")
    monkeypatch.setattr(common, "CONFIG_FILE", str(p))

    cfg = common.load_config()

    assert cfg["ignore_files"] == ["a", "b"], cfg


# ---------------- 宽松真假 ----------------

@pytest.mark.parametrize("value,want", [
    (True, True), (False, False),
    (1, True), (0, False), (2, True),
    ("true", True), ("1", True), ("yes", True), ("on", True),
    ("false", False), ("0", False), ("", False), (None, False),
])
def test_truthy(value, want):
    """`v != 0` 与 `(true/1/yes/on)` 两套规则；任一侧翻转都会让开关"反着生效"。"""
    assert common._truthy(value) is want


def test_ext_downloaders_keeps_good_drops_bad():
    """坏项丢弃、好项保留：用户手写 JSON 打错一个逗号不该让整表消失。"""
    cfg = {"ext_downloaders": []}
    common._apply_ext_downloaders(cfg, {"ext_downloaders": [
        {"name": "aria2", "cmd": "aria2c {url} -d {dest}", "timeout": 300},
        {"name": "", "cmd": "x {url}"},                  # 缺名字
        {"name": "nocmd"},                              # 缺命令
        {"name": "bad", "cmd": "no placeholder"},        # 没有 {url}
        "不是字典",
        {"name": "idm", "cmd": "idman {url}", "timeout": "坏"},
    ]})

    assert cfg["ext_downloaders"] == [
        {"name": "aria2", "cmd": "aria2c {url} -d {dest}", "timeout": 300},
        {"name": "idm", "cmd": "idman {url}", "timeout": 0},
    ], cfg["ext_downloaders"]


def test_ext_downloaders_ignores_non_list():
    cfg = {"ext_downloaders": [{"name": "keep", "cmd": "{url}", "timeout": 0}]}
    common._apply_ext_downloaders(cfg, {"ext_downloaders": "坏"})

    assert cfg["ext_downloaders"] == [{"name": "keep", "cmd": "{url}", "timeout": 0}], cfg


def test_thumb_max_ignores_bad_value():
    cfg = {"thumb_max_bytes": 123}
    common._apply_thumb_max(cfg, {"thumb_max_bytes": ""})
    assert cfg["thumb_max_bytes"] == 123

    common._apply_thumb_max(cfg, {"thumb_max_bytes": "很多"})
    assert cfg["thumb_max_bytes"] == 123


# ---------------- 保存 ----------------

def test_save_config_writes_chinese_raw(tmp_path, monkeypatch):
    """中文不转义：`ensure_ascii` 翻 True 后配置里全是 \\uXXXX，人工改配置看不懂。"""
    p = tmp_path / "config.json"
    monkeypatch.setattr(common, "CONFIG_FILE", str(p))

    common.save_config({"name": "我的文库", "token": None, "port": 8765})

    text = p.read_text(encoding="utf-8")
    assert "我的文库" in text, text
    assert "token" not in text, "None 值没有剔除"
    assert json.loads(text)["port"] == 8765, text


# ---------------- 落位名 ----------------

def test_unique_path_untouched_when_free(tmp_path):
    p = tmp_path / "作品.zip"

    assert common.unique_path(str(p)) == str(p)


def test_unique_path_appends_suffix(tmp_path):
    p = tmp_path / "作品.zip"
    p.write_bytes(b"x")

    assert common.unique_path(str(p)) == str(tmp_path / "作品 (2).zip")


def test_unique_path_accounts_for_taken(tmp_path):
    """本轮计划里已占用的名也要跳过（否则同一批两个文件互相覆盖）。"""
    p = tmp_path / "作品.zip"
    taken = [str(p), str(tmp_path / "作品 (2).zip")]

    assert common.unique_path(str(p), taken) == str(tmp_path / "作品 (3).zip")


def test_clean_term_normalises_symbols():
    assert common.clean_term("A_B") == "A B"
    assert common.clean_term("社团（画师）") == "社团(画师)"
    assert common.clean_term("A、B") == "A,B"


def test_existing_archive_dir_reuses_symbol_variant(tmp_path):
    """磁盘上已有「A、B」而待落位是「A,B」时沿用前者，别另建一个只差符号的兄弟目录。"""
    (tmp_path / "A、B").mkdir()

    assert common.existing_archive_dir("A,B", str(tmp_path)) == "A、B"


def test_existing_archive_dir_prefers_exact(tmp_path):
    (tmp_path / "社团甲").mkdir()

    assert common.existing_archive_dir("社团甲", str(tmp_path)) == "社团甲"


def test_existing_archive_dir_without_root():
    assert common.existing_archive_dir("社团_甲", "") == "社团 甲"


def test_existing_archive_dir_falls_back_to_clean(tmp_path):
    assert common.existing_archive_dir("新 社团", str(tmp_path)) == "新 社团"


def test_existing_archive_dir_empty_becomes_uncategorized(tmp_path):
    assert common.existing_archive_dir("", str(tmp_path)) == "未分类"


def test_symbol_dir_map_cached(tmp_path, monkeypatch):
    """1 秒缓存：同一 root 两次调用只 scandir 一次（导入时每个作品都要问）。"""
    (tmp_path / "A、B").mkdir()
    monkeypatch.setitem(common._SYM_DIR_CACHE, "root", None)
    monkeypatch.setitem(common._SYM_DIR_CACHE, "ts", 0.0)
    calls = []
    real = os.scandir

    def counting(path):
        calls.append(path)
        return real(path)

    monkeypatch.setattr(os, "scandir", counting)

    common._symbol_dir_map(str(tmp_path))
    common._symbol_dir_map(str(tmp_path))

    assert len(calls) == 1, calls


# ---------------- 爬虫日志 ----------------

def test_crawl_log_writes_and_flushes(tmp_path, monkeypatch):
    log = tmp_path / "crawl_log.txt"
    monkeypatch.setattr(common, "CRAWL_LOG_FILE", str(log))

    common.crawl_log("第一行")

    assert "第一行" in log.read_text(encoding="utf-8")


def test_crawl_log_does_not_rotate_small_file(tmp_path, monkeypatch):
    """小于 5MB 时只追加、不轮转（`> 5MB` 写成 `<=` 会把刚写的日志也搬去 .old）。"""
    log = tmp_path / "crawl_log.txt"
    log.write_text("旧内容", encoding="utf-8")
    monkeypatch.setattr(common, "CRAWL_LOG_FILE", str(log))
    monkeypatch.setattr(common, "_crawl_log_fp", None)

    common.crawl_log("新的一行")

    assert "旧内容" in log.read_text(encoding="utf-8"), "小文件被轮转了"
    assert not (tmp_path / "crawl_log.txt.old").exists()


def test_crawl_log_rotates_when_large(tmp_path, monkeypatch):
    """超过 5MB 先搬到 .old（否则日志无限长，面板读日志越来越慢）。"""
    log = tmp_path / "crawl_log.txt"
    log.write_bytes(b"x" * (5 * 1024 * 1024 + 16))
    monkeypatch.setattr(common, "CRAWL_LOG_FILE", str(log))
    monkeypatch.setattr(common, "_crawl_log_fp", None)

    common.crawl_log("新的一行")

    old = tmp_path / "crawl_log.txt.old"
    assert old.is_file(), sorted(str(p) for p in tmp_path.iterdir())
    assert "新的一行" in log.read_text(encoding="utf-8")
    assert "新的一行" not in old.read_text(encoding="utf-8")


def test_crawl_log_survives_unwritable_file(tmp_path, monkeypatch):
    """写盘失败只记 debug，不能把爬取带崩。"""
    monkeypatch.setattr(common, "CRAWL_LOG_FILE", str(tmp_path / "no_dir" / "x.log"))
    monkeypatch.setattr(common, "_crawl_log_fp", None)

    common.crawl_log("随便")          # 目录不存在 → 内部 ensure_dir 会建；至少不抛例外


# ---------------- pip common 合并 ----------------

def test_merge_pip_common_without_site_packages(monkeypatch):
    """没有 site-packages 时直接回 False（老调用方据此判断要不要继续）。"""
    monkeypatch.setattr(sys, "path", ["."])

    assert common.merge_pip_common() is False


# ---------------- 补：把 common.py 的 16 个存活变异点逐个钉死 ----------------

def test_no_bytecode_written_even_in_fresh_process():
    """`sys.dont_write_bytecode = True` 写成 False 时，本进程里断言看不出来
    （conftest 早就把它置 True 了）——所以要在**干净子进程**里验证导入后才生效。"""
    import subprocess
    code = ("import sys; sys.path.insert(0, %r); import common; "
            "print(sys.dont_write_bytecode)" % PROG_DIR)
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=PROG_DIR)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "True", "导入 common 没有关掉 .pyc 写盘（变异器会读到旧字节码）"


def test_ensure_dir_passes_exist_ok(tmp_path, monkeypatch):
    """第二次 ensure_dir 不能抛：`exist_ok=True` 被改成 False 时异常被 except 吞掉，
    目录照样在，只有**看参数**才判得出来（否则建目录这步变成"每次都失败但不报错"）。"""
    seen = []
    real = os.makedirs

    def spy(path, **kw):
        seen.append(kw)
        return real(path, **kw)

    monkeypatch.setattr(os, "makedirs", spy)
    common.ensure_dir(str(tmp_path / "x"))
    assert seen and seen[0].get("exist_ok") is True, seen


def test_crawl_log_prints_flushed(tmp_path, monkeypatch):
    """控制台那份必须 flush：pythonw 下缓冲不刷就是"爬虫在跑但界面一行日志没有"。"""
    monkeypatch.setattr(common, "CRAWL_LOG_FILE", str(tmp_path / "c.log"))
    monkeypatch.setattr(common, "_crawl_log_fp", None)
    got = []
    monkeypatch.setattr("builtins.print", lambda *a, **kw: got.append(kw))

    common.crawl_log("x")

    assert got and got[0].get("flush") is True, got


def test_crawl_log_creates_its_own_dir(tmp_path, monkeypatch):
    """日志目录缺失时要先建**它自己所在的目录**（`dirname or APP_DIR` 写错就会去建 _app）。"""
    target = tmp_path / "深" / "一层" / "c.log"
    monkeypatch.setattr(common, "CRAWL_LOG_FILE", str(target))
    monkeypatch.setattr(common, "_crawl_log_fp", None)
    seen = []
    real = common.ensure_dir
    monkeypatch.setattr(common, "ensure_dir", lambda p: seen.append(p) or real(p))

    common.crawl_log("x")

    assert seen and seen[0] == str(target.parent), seen


def test_crawl_log_failure_logs_debug_with_traceback(tmp_path, monkeypatch, caplog):
    """写盘失败要带 exc_info 记 debug——不带栈就只剩"写不进去"三个字，查不出为什么。

    用 caplog 而不是给 `logging.getLogger` 打桩：`common.logging` 就是标准库 logging 模块，
    打它等于把 pytest 自己的日志插件一起废掉（会以 INTERNALERROR 收场）。
    """
    import logging as _logging
    monkeypatch.setattr(common, "CRAWL_LOG_FILE", str(tmp_path / "c.log"))
    monkeypatch.setattr(common, "_crawl_log_fp", None)
    monkeypatch.setattr(common, "_crawl_log_rotate",
                        lambda: (_ for _ in ()).throw(OSError("boom")))

    with caplog.at_level(_logging.DEBUG, logger="common"):
        common.crawl_log("x")

    recs = [r for r in caplog.records if r.name == "common" and r.levelno == _logging.DEBUG]
    assert recs, "写盘失败没有任何 debug 记录：%s" % [r.getMessage() for r in caplog.records]
    assert recs[0].exc_info, "没有 exc_info，等于只说了'失败'没说为什么"


def test_config_root_prefers_environment_root(tmp_path, monkeypatch):
    """`ROOT_DIR or DEFAULT_LIB_ROOT` 写反成 `and` → 明明设了 --root 却用默认库。"""
    monkeypatch.setattr(common, "ROOT_DIR", str(tmp_path / "env根"))
    monkeypatch.setattr(common, "DEFAULT_LIB_ROOT", str(tmp_path / "默认根"))
    monkeypatch.setattr(common, "CONFIG_FILE", str(tmp_path / "无.json"))

    assert common.load_config()["root"] == str(tmp_path / "env根")


def test_auto_reconcile_false_is_honoured(tmp_path, monkeypatch):
    """`v is False` 改成 `v is True` → config 里写 false 反而开启后台归位（会自己搬文件）。"""
    cfgf = tmp_path / "config.json"
    cfgf.write_text(json.dumps({"auto_reconcile": False}), encoding="utf-8")
    monkeypatch.setattr(common, "CONFIG_FILE", str(cfgf))
    monkeypatch.setattr(common, "ROOT_DIR", "")

    assert common.load_config()["auto_reconcile"] is False


def test_clean_term_fallback_when_parser_missing(monkeypatch):
    """解析器 import 失败时的兜底：`str(term or "")` 写成 `and` → 返回空串，
    整库立刻多出一个名字为空的社团目录。"""
    monkeypatch.setitem(sys.modules, "djc_parse", None)      # 让 import 直接 ImportError

    assert common.clean_term("A_B  C") == "A B  C", "兜底只做 _ → 空格 + strip"
    assert common.clean_term("A_B") == "A B"


def test_symbol_dir_map_recomputes_when_stale(tmp_path, monkeypatch):
    """`root 相同 and 未过期` 写成 `or` → 缓存永不过期：新建的目录 1 秒后仍看不见。"""
    (tmp_path / "新社").mkdir()
    monkeypatch.setitem(common._SYM_DIR_CACHE, "root", str(tmp_path))
    monkeypatch.setitem(common._SYM_DIR_CACHE, "ts", 0.0)          # 早就过期
    monkeypatch.setitem(common._SYM_DIR_CACHE, "map", {"__stale__": "旧"})

    got = common._symbol_dir_map(str(tmp_path))

    assert "__stale__" not in got, got
    assert "新社" in got.values() or "新社" in got, got


def _fake_pip_common(tmp_path, body):
    """造一个假的 site-packages/common.py 并把 sys.path 指过去。"""
    sp = tmp_path / "site-packages"
    sp.mkdir()
    (sp / "common.py").write_text(body, encoding="utf-8")
    return sp


def test_merge_pip_common_merges_public_names_only(tmp_path, monkeypatch):
    """合并规则：公开名并入、下划线私有名不并、已有同名不被覆盖、成功返回 True。
    这几条各对应一个变异点（`not name.startswith`、`and → or`、`return True`）。"""
    sp = _fake_pip_common(tmp_path, "PIP_ONLY = 1\n_private = 2\nAPP_DIR = '被覆盖了'\n")
    monkeypatch.setattr(sys, "path", [str(sp)])
    monkeypatch.setattr(common, "APP_DIR", "本项目")
    for n in ("PIP_ONLY", "_private"):
        monkeypatch.delattr(common, n, raising=False)

    ok = common.merge_pip_common()

    assert ok is True, "合并成功必须回 True（调用方据此判断 pip 版是否可用）"
    assert common.PIP_ONLY == 1, "公开名没并进来"
    assert not hasattr(common, "_private"), "下划线私有名被并进来了"
    assert common.APP_DIR == "本项目", "本文件已有的名字被 pip 版覆盖了"


def test_merge_pip_common_skips_non_site_packages_paths(tmp_path, monkeypatch):
    """只认 site-packages 下的同名模块；普通目录里放个 common.py 不能被当 pip 版
    （反过滤会让仓库自己的 common.py 顶替 pip 版，jmcomic 直接崩）。"""
    plain = tmp_path / "普通目录"
    plain.mkdir()
    (plain / "common.py").write_text("PIP_ONLY = 9\n", encoding="utf-8")
    monkeypatch.setattr(sys, "path", [str(plain)])
    monkeypatch.delattr(common, "PIP_ONLY", raising=False)

    assert common.merge_pip_common() is False
    assert not hasattr(common, "PIP_ONLY")


def test_auto_reconcile_true_is_honoured(tmp_path, monkeypatch):
    """`v is False` 写成 `v is True` 时，config 里写 **true** 反而被当成关闭——
    用户明明开着后台归位却永不执行（false 那一支恰好等价，所以只在 true 上暴露）。"""
    cfgf = tmp_path / "config.json"
    cfgf.write_text(json.dumps({"auto_reconcile": True}), encoding="utf-8")
    monkeypatch.setattr(common, "CONFIG_FILE", str(cfgf))
    monkeypatch.setattr(common, "ROOT_DIR", "")

    assert common.load_config()["auto_reconcile"] is True


def test_merge_pip_common_import_failure_returns_false(tmp_path, monkeypatch):
    """pip 版 common 自己 import 崩了要回 False（而不是 True）——调用方据此决定
    要不要退回不用 jmcomic；回 True 会让它带着半个模块去跑，后面报错更难查。"""
    sp = _fake_pip_common(tmp_path, "raise RuntimeError('pip common 自己炸了')\n")
    monkeypatch.setattr(sys, "path", [str(sp)])
    saved = sys.modules.get("common")

    assert common.merge_pip_common() is False
    assert sys.modules.get("common") is saved, "失败后没有把 sys.modules['common'] 还原"
