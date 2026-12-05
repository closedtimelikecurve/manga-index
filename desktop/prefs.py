# -*- coding: utf-8 -*-
"""desktop/prefs.py —— 控制台自己的界面偏好（`_state/console_prefs.json`）。

## 为什么这些键不进 config.json

`config.json` 是**服务端**配置：三个实例共用一份，改它等于改服务行为（`devops.py` 的
`_SAFE_KEYS` 就是那条边界的注释）。这里存的东西服务端根本看不见——主题色、字号、
轮询间隔、日志行数、关窗行为、启动时自动拉起哪些实例——它只属于"这台机器上的这个
控制台窗口"。所以它和 `console_instances.json`（每个实例的启动参数覆盖）并列，
落在控制台自己的状态目录里。

## 三条纪律

1. **不为偏好上开发者口令**。`devops.py` 的判据是「做错了要不要人工去捡」；这里任何
   一项最坏结果是"看着别扭"，点一下「恢复默认」就回来了。为了把字号调大先去设一个
   口令，是把门槛装在了不该装的地方。
2. **非法值回落「当前值」，不是回落默认值**。写坏一个键不该顺手把别的键也洗掉，
   `normalize(raw, base)` 的 `base` 参数就是为此存在：能夹的夹进区间，认不出的留原位。
3. **读写都不许抛**。这个模块在托盘、控制台页、`app_shell` 三条启动路径上被调用，
   坏一个 JSON 就能让应用起不来——那比"设置没生效"贵得多。所以读失败一律退回全默认，
   写失败返回 `(False, 原因)` 交给调用方去提示。

## 数值范围为什么焊死

控制台拿 `pollSeconds` 直接 `setInterval(sec * 1000)`：一个 0.05 秒的轮询能把
WebView2 的 CPU 占满；`logLines` 虽然会被 `instances.tail()` 夹到 1..800，但前端也拿
它算行数。所以这里先夹一遍——`_clamp` 比事后解释"为什么卡"便宜得多。
"""
import json
import os


PREFS_FILE = "console_prefs.json"
"""`_state/console_prefs.json`。与 `console_instances.json` 并列，都不进 `config.json`。"""

ACCENTS = (
    {"id": "magenta", "name": "品红", "accent": "#ff3df2", "accent2": "#b06bff"},
    {"id": "violet", "name": "紫罗兰", "accent": "#8f7bff", "accent2": "#4fd1ff"},
    {"id": "cyan", "name": "青", "accent": "#3df2e0", "accent2": "#6bb8ff"},
    {"id": "lime", "name": "青柠", "accent": "#9dff3d", "accent2": "#3dd6a0"},
    {"id": "amber", "name": "琥珀", "accent": "#ffb03d", "accent2": "#ff6b8a"},
    {"id": "slate", "name": "灰蓝", "accent": "#cfd3e6", "accent2": "#8f96b8"},
)
"""主题色板。每项必须成对给两个色：`--accent` 与 `--accent2` 一起组成按钮渐变，
只给一个主色的话渐变会撞成脏色。"""

ACCENT_IDS = tuple(a["id"] for a in ACCENTS)

FONT_SCALES = (0.9, 1.0, 1.15, 1.3)
"""界面缩放的可选档。CSS 侧靠 `zoom` + 宽高同除实现（见 control.css），
区间内的连续值也接受，只是 UI 只给这四个按钮。"""

FONT_RANGE = (0.9, 1.3)
POLL_RANGE = (2, 15)
LINES_RANGE = (50, 800)

DEFAULTS = {
    "accent": "magenta",      # 与 3.9.45 的观感一致：老用户升级后看不出变化
    "fontScale": 1.0,
    "compact": False,
    "pollSeconds": 3,         # control.js 里原本硬编码的 3000ms
    "logLines": 200,          # control.js 里原本硬编码的 200 行
    "closeToTray": True,      # 3.9.44 起的行为
    "notify": True,
    "autoStart": [],          # 默认不自动拉起：老用户装上新版不该突然多出两个进程
    "runAtLogin": False,      # 登录 Windows 后启动控制台（注册表 Run 键，见 autostart.py）
    "startMinimized": False,  # 登录启动时直接收进托盘，不弹窗口
}

_KEYS = tuple(DEFAULTS)


def path(core):
    """偏好文件的绝对路径。与 `devops.state_dir()` 同一个算法，但不 import 它：
    那一层会拖进 `services.roles`，而这条路径在托盘轮询里也要用。"""
    return os.path.join(str(core.APP_DIR), "_state", PREFS_FILE)


def sids():
    """三个实例的 id，按控制台里的显示顺序。

    从 `instances.SPECS` 取而不是在这里抄一份——抄一份迟早会和实例表对不上，
    而"自动拉起一个不存在的实例"表现为启动时报一句看不懂的错。
    """
    import instances
    return [s["id"] for s in instances.SPECS]


# ---------------------------------------------------------------- 归一化

def _clamp(value, low, high):
    if value < low:
        return low
    return high if value > high else value


def _num(raw, base, low, high, cast=int):
    """认不出的值留 `base`（当前值），认得但越界的夹进区间。"""
    try:
        value = cast(raw)
    except (TypeError, ValueError):
        return base
    if value != value:                     # NaN：能过 float()，但任何比较都是假
        return base
    return _clamp(value, low, high)


def _bool(raw, base):
    """兼容 JSON bool、0/1 与 "on"/"off" 这类字符串——设置面板与手改文件都会进来。"""
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        text = raw.strip().lower()
        if text in ("1", "true", "yes", "on"):
            return True
        if text in ("0", "false", "no", "off"):
            return False
    return base


def _auto_list(raw, base):
    """启动时自动拉起的实例：去重、丢掉认不出的 id、按 `instances.SPECS` 的顺序。"""
    want = raw if isinstance(raw, list) else (base if isinstance(base, list) else [])
    picked = set(str(x) for x in want if isinstance(x, (str, int)))
    return [sid for sid in sids() if sid in picked]


def normalize(raw, base=None):
    """把任意输入收成一份合法偏好。`base` 是非法值要退回的那一份（默认=默认值）。"""
    cur = dict(DEFAULTS)
    if isinstance(base, dict):
        cur.update({k: v for k, v in base.items() if k in DEFAULTS})
    raw = raw if isinstance(raw, dict) else {}
    out = {"accent": cur["accent"], "fontScale": cur["fontScale"],
           "compact": cur["compact"], "pollSeconds": cur["pollSeconds"],
           "logLines": cur["logLines"], "closeToTray": cur["closeToTray"],
           "notify": cur["notify"], "autoStart": cur["autoStart"],
           "runAtLogin": cur["runAtLogin"],
           "startMinimized": cur["startMinimized"]}
    if raw.get("accent") in ACCENT_IDS:
        out["accent"] = raw["accent"]
    out["fontScale"] = round(_num(raw.get("fontScale"), cur["fontScale"],
                                 FONT_RANGE[0], FONT_RANGE[1], float), 2)
    out["pollSeconds"] = _num(raw.get("pollSeconds"), cur["pollSeconds"],
                              POLL_RANGE[0], POLL_RANGE[1])
    out["logLines"] = _num(raw.get("logLines"), cur["logLines"],
                           LINES_RANGE[0], LINES_RANGE[1])
    for key in ("compact", "closeToTray", "notify", "runAtLogin", "startMinimized"):
        out[key] = _bool(raw.get(key), cur[key])
    out["autoStart"] = _auto_list(raw.get("autoStart"), cur["autoStart"])
    return out


# ---------------------------------------------------------------- 读写

def _load_raw(core):
    try:
        with open(path(core), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load(core):
    """当前偏好（永远是一份完整、合法的 dict）。"""
    return normalize(_load_raw(core))


def save(core, values):
    """原子写 → (ok, message)。临时名带 pid：8765 与 8766 是两个进程，同名 tmp 会互相截断。"""
    target = path(core)
    tmp = "%s.%d.tmp" % (target, os.getpid())
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(values, f, ensure_ascii=False, indent=2)
        os.replace(tmp, target)
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False, "写入偏好文件失败：%s" % e
    return True, "已保存"


def _sync_login(enabled):
    """把注册表启动项拉成 `enabled`。单独一层是为了测试能替换掉它——
    单测不该去动开发机真实的 HKCU\\...\\Run。"""
    import autostart
    return autostart.sync(bool(enabled))


def set_prefs(core, patch):
    """合并写入 → (ok, message, 完整偏好)。`patch` 里认不得的键直接丢掉。

    `runAtLogin` 不只是一条偏好：它对应注册表里的一条启动项（`desktop/autostart.py`）。
    所以保存时要把注册表拉成跟偏好一致——**每次都同步**，不只"开关变了才同步"：
    用户挪过 exe 位置之后重按一次保存，注册表那条陈旧路径就该被改写，
    否则他会以为"我明明又勾了一次"。
    """
    values = normalize(patch if isinstance(patch, dict) else {}, load(core))
    ok, why = save(core, values)
    if not ok:
        return False, why, load(core)
    note = "设置已保存（外观立即生效；托盘行为与自启在下次触发时生效）"
    try:
        synced, msg = _sync_login(values.get("runAtLogin"))
    except Exception as e:                 # noqa: BLE001 —— 注册表写不了不该让偏好保存失败
        synced, msg = False, "同步开机自启失败：%s" % e
    if not synced:
        note = "设置已保存，但开机自启没同步成功：%s" % msg
    elif values.get("runAtLogin"):
        note = "设置已保存；%s" % msg
    return True, note, values


def reset(core):
    """恢复默认 → (ok, message, 完整偏好)。**顺手把开机自启关掉**：重置的含义是
    "回到我刚装上的样子"，而新装的应用不会占一条登录启动项。"""
    values = dict(DEFAULTS, autoStart=[])
    ok, why = save(core, values)
    if not ok:
        return False, why, load(core)
    try:
        _sync_login(False)
    except Exception as e:                 # noqa: BLE001 —— 摘不掉也要能恢复默认
        print("[prefs] 恢复默认时没能摘掉登录启动项：%s" % e)
    return True, "已恢复默认设置", values


def update_flag(core, key, value):
    """改一个键并落盘，**不碰注册表**（`set_run_at_login` 用：注册表那边已经写完了，
    再走一遍 `set_prefs` 会又同步一次，白写一条一模一样的键值）。"""
    values = load(core)
    values[key] = value
    values = normalize(values, values)
    ok, why = save(core, values)
    if not ok:
        raise OSError(why)
    return values


# ---------------------------------------------------------------- 给壳用的读口

def get(core, key):
    """单个键（带默认值兜底）。托盘、app_shell 都走这里，不自己去读文件。"""
    values = load(core)
    return values.get(key, DEFAULTS.get(key))


def close_to_tray(core):
    return bool(get(core, "closeToTray"))


def notify_on(core):
    return bool(get(core, "notify"))


def auto_start(core):
    return list(get(core, "autoStart") or [])


def start_minimized(core):
    """登录自启时是否直接收进托盘。只在 `runAtLogin` 那条路径上有意义。"""
    return bool(get(core, "startMinimized"))


def accent_of(values):
    """把 accent id 换成两个色值；认不出就退回默认那套。"""
    want = (values or {}).get("accent") if isinstance(values, dict) else None
    for item in ACCENTS:
        if item["id"] == want:
            return dict(item)
    return dict(ACCENTS[0])
