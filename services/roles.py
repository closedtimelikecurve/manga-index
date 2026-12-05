# -*- coding: utf-8 -*-
"""services/roles.py —— 两级权限（用户 / 开发者）的存储与校验。

## 这不是一道安全边界，先把定位说清楚

能在这台机器上双击 `Index Desktop.exe` 的人，本来就能打开 `config.json` 改，也能在任务
管理器里结束 `pythonw.exe`。所以桌面控制台的「用户 / 开发者」两级真正买到的是
**防误触**：把不可逆的按钮（恢复备份、删作品、改根目录）从日常视野里移开，多点一次
确认。它挡不住有意的本地使用者，那也不该用密码去挡。

**但 API 侧不是同一个故事**：`/api/delete`、`/api/backup/restore` 这些端点是给手机
（配对设备令牌）用的，那边没有"我在自己键盘前"这个前提。所以同一套角色在 HTTP
一层是真边界——设备被降级成 `user` 之后，它的令牌就再也调不动那几个端点。

## 两条存储，别混

  * **控制台会话** —— 角色只在**内存**里，进程退出即回到 `user`。落盘的只有开发者
    口令的哈希（`_state/console_dev.json`），所以"上次忘了关"这种事故在结构上不存在。
  * **设备角色** —— 跟设备令牌一起存在 `_state/pair_devices.json` 的 `role` 字段，
    由 `services/pair_devices.py` 持有，本模块只提供规范化与取值。

## 口令的存法

只存 `sha256("idx-role:" + 口令)`。与 `pair_devices` 存令牌哈希同理：文件被看到也
拿不到可用口令。撞上彩虹表的风险由域前缀承担——本项目就一个口令，不做 KDF 拉伸，
因为它的作用只是挡住"顺手点一下"，不是挡住离线爆破。

忘记口令的处理是**删文件**：删掉 `_state/console_dev.json` 后下次启动会要求重新设置。
这是有意为之——不给"后门问题"留实现，省得它变成真正的绕过路径。
"""
import hashlib
import json
import os

ROLE_USER = "user"
ROLE_DEV = "dev"
ROLES = (ROLE_USER, ROLE_DEV)

_FILE = "console_dev.json"
_TAG = "idx-role:"
MIN_SECRET = 4
"""口令最短长度。只防误触，不追求强度，所以门槛设得很低。"""


def normalize(role):
    """任何值都归一到两个合法角色之一；不认识的一律降级成 `user`（fail-closed）。"""
    text = str(role or "").strip().lower()
    return text if text in ROLES else ROLE_USER


def hash_secret(text):
    """口令哈希。带域前缀是为了与 `pair_devices` 的令牌哈希分开命名空间。"""
    return hashlib.sha256((_TAG + str(text or "")).encode("utf-8")).hexdigest()


def path(state_dir):
    return os.path.join(state_dir, _FILE)


def load(state_dir):
    """读控制台开发者配置。坏文件按"没有口令"处理——后果是要求重新设置，
    而不是把门锁死或把门打开。"""
    try:
        with open(path(state_dir), encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(state_dir, data):
    """原子写。临时文件名带 pid：8765/8766 是两个进程，同名 tmp 会互相截断
    （`pair_devices._save` 的注释记着那次事故）。"""
    os.makedirs(state_dir, exist_ok=True)
    target = path(state_dir)
    tmp = "%s.%d.tmp" % (target, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, target)


def has_secret(state_dir):
    """有没有设过开发者口令。没设过时控制台要先"设置"再"解锁"。"""
    return bool(load(state_dir).get("dev_hash"))


def check_secret(state_dir, text):
    """口令对不对。恒时比较，避免按响应时间猜前缀。"""
    import hmac
    want = str(load(state_dir).get("dev_hash") or "")
    if not want:
        return False
    return hmac.compare_digest(hash_secret(text), want)


def set_secret(state_dir, text, now=None):
    """设置/重置口令 → (ok, message)。"""
    import time
    clean = str(text or "")
    if len(clean) < MIN_SECRET:
        return False, "口令至少 %d 个字符" % MIN_SECRET
    data = load(state_dir)
    data["dev_hash"] = hash_secret(clean)
    data["since"] = float(now if now is not None else time.time())
    try:
        save(state_dir, data)
    except OSError as e:
        return False, "写入口令失败：%s" % e
    return True, "开发者口令已设置"


def clear_secret(state_dir):
    """删掉口令（忘记口令时的唯一出路：删文件重设）。"""
    try:
        os.remove(path(state_dir))
    except FileNotFoundError:
        return False
    except OSError:
        return False
    return True


def console_role(unlocked):
    """会话角色。`unlocked` 由调用方（控制台会话）持有，**不落盘**。"""
    return ROLE_DEV if unlocked else ROLE_USER
