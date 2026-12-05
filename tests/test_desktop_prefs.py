# -*- coding: utf-8 -*-
"""控制台设置（`desktop/prefs.py`）的守卫。

守的是三件在界面上看不出来、出问题却很难查的事：

1. **非法值只回落自己**。手改 `console_prefs.json` 时写坏一个 `fontScale`，
   不该顺手把 `pollSeconds` 和 `accent` 一起洗掉——那样用户看到的是"我只改了一个字，
   整套设置没了"；
2. **数值必须夹在区间内**。`pollSeconds` 会被前端直接乘 1000 交给 `setInterval`，
   一个 0.01 秒的轮询能把 WebView2 的 CPU 占满，而这种卡顿在界面上表现为"控制台卡死"，
   现场根本看不出是设置引起的；
3. **坏文件不许拦住启动**。托盘、控制台页、`app_shell` 三条路径都会读这个文件，
   读失败必须退回全默认而不是抛异常——否则一个半截 JSON 就能让应用起不来。

另外守一条结构性的事：`prefs.DEFAULTS` 的键要与 `normalize()` 的返回值完全一致。
两份键表漂移的表现是"某项设置保存后重开又变回去"，排查时最容易被当成缓存问题。
"""
import json
import os
import sys
from types import SimpleNamespace

import pytest

PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PROG_DIR, "desktop"))

import prefs  # noqa: E402 —— 必须在 sys.path 补上 desktop/ 之后


@pytest.fixture()
def core(tmp_path):
    """最小 core：`prefs` 只用得到 `APP_DIR`（与 `desktop/rt.py` 的那个同名属性）。"""
    root = tmp_path / "app"
    (root / "_state").mkdir(parents=True)
    return SimpleNamespace(APP_DIR=str(root))


@pytest.fixture(autouse=True)
def no_registry(monkeypatch):
    """**测试绝不许碰真实的 HKCU\\...\\Run**。

    `set_prefs()` 与 `reset()` 会把注册表启动项拉成跟偏好一致（见 `desktop/autostart.py`）。
    在开发机上跑一遍单测，就能把人家真在用的「开机自启」悄悄删掉——这种破坏完全不报错，
    用户下次登录才发现应用没起来。所以整个模块换成只记账的假实现，
    想断言"有没有去同步"的用例读 `calls`。
    """
    calls = []

    def fake(enabled):
        calls.append(bool(enabled))
        return True, "已同步（测试替身）"

    monkeypatch.setattr(prefs, "_sync_login", fake)
    return calls


def _write(core, data):
    with open(prefs.path(core), "w", encoding="utf-8") as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


# ---------------------------------------------------------------- 默认与键表

def test_defaults_cover_every_key():
    """默认值的键集合 == normalize({}) 的键集合（防两处键表漂移）。"""
    assert set(prefs.normalize({})) == set(prefs.DEFAULTS)


def test_missing_file_gives_defaults(core):
    assert prefs.load(core) == prefs.normalize({})


def test_default_auto_start_is_empty():
    """默认不自动拉起任何实例：装上新版不该凭空多出两个后台进程。"""
    assert prefs.DEFAULTS["autoStart"] == []
    assert prefs.auto_start(SimpleNamespace(APP_DIR="/nonexistent")) == []


# ---------------------------------------------------------------- 归一路径

def test_bad_value_keeps_other_keys(core):
    """写坏一个键，别的键（尤其是用户刚调好的主题色）必须原样留着。"""
    base = prefs.normalize({"accent": "cyan", "pollSeconds": 7})
    out = prefs.normalize({"fontScale": "很大", "accent": "cyan"}, base)
    assert out["fontScale"] == 1.0          # 认不出的回落当前值
    assert out["accent"] == "cyan"
    assert out["pollSeconds"] == 7


def test_numbers_are_clamped():
    """越界值夹进区间——0.01 秒的轮询会让界面卡死，且看不出是设置引起的。"""
    out = prefs.normalize({"pollSeconds": 0.01, "logLines": 100000})
    assert out["pollSeconds"] == prefs.POLL_RANGE[0]
    assert out["logLines"] == prefs.LINES_RANGE[1]
    assert prefs.normalize({"fontScale": 9})["fontScale"] == prefs.FONT_RANGE[1]


def test_unknown_accent_falls_back():
    """色 id 认不出就退回当前值（不是第一个）——否则换版本后配色会自己跳。"""
    assert prefs.normalize({"accent": "rainbow"})["accent"] == prefs.DEFAULTS["accent"]
    assert prefs.normalize({"accent": "rainbow"}, {"accent": "lime"})["accent"] == "lime"


def test_auto_start_filtered_and_ordered():
    """自启列表按 instances.SPECS 的顺序去重，认不出的 id 丢掉。

    顺序要定死：`app_shell` 是顺序拉起的，本地实例先于远程实例起来，
    控制台第一屏才不会是"远程已就绪 / 本地还在等端口"。
    """
    out = prefs.normalize({"autoStart": ["remote", "local", "nope", "remote", 3]})
    assert out["autoStart"] == ["local", "remote"]
    assert prefs.normalize({"autoStart": "local"})["autoStart"] == []


def test_bool_accepts_strings():
    """手改文件写 "off" 也算关——设置面板与手改都会进到这里。"""
    out = prefs.normalize({"closeToTray": "off", "notify": "1", "compact": 0})
    assert out["closeToTray"] is False
    assert out["notify"] is True
    assert out["compact"] is False


# ---------------------------------------------------------------- 读写

def test_save_is_atomic_and_roundtrips(core):
    """保存后立刻能读回，且临时文件不残留（8765/8766 两个进程同目录写）。"""
    ok, _msg, values = prefs.set_prefs(core, {"accent": "violet", "pollSeconds": 5})
    assert ok
    assert prefs.load(core) == values
    leftovers = [n for n in os.listdir(os.path.dirname(prefs.path(core))) if n.endswith(".tmp")]
    assert leftovers == []


def test_corrupt_file_does_not_raise(core):
    """半截 JSON 退回默认：这条路径在托盘里跑，抛出去就是一个死掉的轮询线程。"""
    _write(core, '{"accent": "cyan",')
    assert prefs.load(core) == prefs.normalize({})


def test_non_dict_file_does_not_raise(core):
    _write(core, "[1, 2, 3]")
    assert prefs.load(core) == prefs.normalize({})


def test_reset_clears_everything(core):
    prefs.set_prefs(core, {"accent": "amber", "autoStart": ["local"], "compact": True})
    ok, _msg, values = prefs.reset(core)
    assert ok
    assert values == prefs.normalize({})
    assert values["autoStart"] == []


def test_set_prefs_drops_unknown_keys(core):
    """认不得的键不落盘：`console_prefs.json` 里堆着历史键会让人以为它们还有效。"""
    prefs.set_prefs(core, {"accent": "lime", "还有这个": 1})
    with open(prefs.path(core), encoding="utf-8") as f:
        saved = json.load(f)
    assert "还有这个" not in saved
    assert set(saved) == set(prefs.DEFAULTS)


# ---------------------------------------------------------------- 给壳用的读口

def test_accent_lookup_returns_pair():
    """每个色板项必须成对给两个色：只给主色时按钮渐变会撞成脏色。"""
    for item in prefs.ACCENTS:
        assert item["accent"] and item["accent2"]
    assert prefs.accent_of({"accent": "cyan"})["accent"] == "#3df2e0"
    assert prefs.accent_of({"accent": "nope"})["id"] == prefs.ACCENTS[0]["id"]
    assert prefs.accent_of(None)["id"] == prefs.ACCENTS[0]["id"]


# ---------------------------------------------------------------- 开机自启

def test_run_at_login_defaults_off():
    """默认不占登录启动项：装上一个新软件不该悄悄给自己加一条开机自启。"""
    assert prefs.DEFAULTS["runAtLogin"] is False
    assert prefs.DEFAULTS["startMinimized"] is False
    assert prefs.normalize({})["runAtLogin"] is False


def test_run_at_login_bool_from_string():
    """手改文件写 true/false/on/off 都要认——设置面板与手改走同一条归一路径。"""
    assert prefs.normalize({"runAtLogin": "on"})["runAtLogin"] is True
    assert prefs.normalize({"runAtLogin": "0"})["runAtLogin"] is False
    assert prefs.normalize({"runAtLogin": 1}, {"runAtLogin": False})["runAtLogin"] is True


def test_set_prefs_syncs_registry_to_flag(core, no_registry):
    """保存偏好时把注册表拉成一致——这是"勾了却没生效"唯一的防线。"""
    prefs.set_prefs(core, {"runAtLogin": True})
    assert no_registry == [True]
    prefs.set_prefs(core, {"runAtLogin": False})
    assert no_registry == [True, False]


def test_set_prefs_always_resyncs(core, no_registry):
    """**每次都同步**，不只开关翻转时同步。

    用户挪过 exe 之后，注册表里那条还指着旧路径；他按一次保存（哪怕没动这一项）
    就该被改写成新路径。只在"值变了才写"的话，这种情况永远修不好。
    """
    prefs.set_prefs(core, {"runAtLogin": True, "accent": "cyan"})
    prefs.set_prefs(core, {"accent": "lime"})           # 这一项没动
    assert no_registry == [True, True]


def test_sync_failure_does_not_lose_settings(core, monkeypatch):
    """注册表写不进去（组策略/杀软/权限）时，其它设置仍要保存成功。

    否则用户调好的字号配色会因为一条没权限写的注册表值整份丢掉。
    """
    monkeypatch.setattr(prefs, "_sync_login", lambda on: (False, "拒绝访问"))
    ok, msg, values = prefs.set_prefs(core, {"accent": "amber", "runAtLogin": True})
    assert ok
    assert "没同步成功" in msg
    assert prefs.load(core)["accent"] == "amber"


def test_reset_turns_login_off(core, no_registry):
    """恢复默认要顺手摘掉登录启动项：重置的含义是"回到刚装上的样子"。"""
    prefs.set_prefs(core, {"runAtLogin": True})
    no_registry.clear()
    prefs.reset(core)
    assert no_registry == [False]


def test_start_minimized_readable(core):
    assert prefs.start_minimized(core) is False
    prefs.set_prefs(core, {"startMinimized": True})
    assert prefs.start_minimized(core) is True


def test_update_flag_does_not_touch_registry(core, no_registry):
    """`update_flag` 只落盘、不同步注册表——注册表那边已经由调用方写完了。"""
    prefs.update_flag(core, "runAtLogin", True)
    assert no_registry == []
    assert prefs.load(core)["runAtLogin"] is True
