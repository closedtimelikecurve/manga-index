# -*- coding: utf-8 -*-
"""控制台两级权限：用户 / 开发者。

这套东西分两半，边界完全不同：

  * **控制台会话**（`services/roles.py`）—— 角色只在内存里，落盘的只有开发者口令
    哈希。它买的是"防误触"，不是安全边界：能双击 `Index Desktop.exe` 的人本来就能改
    config.json。所以这里的测试守的是**语义**（没解锁就该被拒、解锁后放行、
    关窗即失效），不是"能不能被绕过"。
  * **设备角色**（`services/role_gate.py` + `app.py:_token_gate`）—— 这一半是**真
    边界**：手机拿着设备令牌，被降成 user 之后就不能再调 `/api/delete` 这类真删
    文件的端点。所以这里必须端到端打 HTTP，断言 403 真的发出去。

两个最容易写错的地方，各有一条用例钉住：

  1. `verify()` 缺省角色必须是 **dev** 而不是 user —— 升级前签发的记录没有 `role`
     字段，缺省 user 等于"升级服务端 = 所有手机立刻失去删除权"，那是功能回退。
  2. 判定只能落在**凭据**上。网页端和安卓端从来没有角色概念（`import.js:32` 就
     `POST /api/config`），任何"看请求头里带没带角色"的写法都会让它们全体 403。
"""
import json
from types import SimpleNamespace

import pytest

import app as main_app
import common
import services.pair_devices as pd
import services.role_gate as rg
import services.roles as roles

REMOTE = {"REMOTE_ADDR": "100.99.1.1"}          # 非回环，才会走门禁


@pytest.fixture()
def state(tmp_path):
    d = tmp_path / "_state"
    d.mkdir()
    return d


@pytest.fixture()
def env(tmp_path, monkeypatch, state):
    """隔离到临时 _state，主令牌留空（走设备令牌分支才测得到角色）。"""
    monkeypatch.setattr(common, "STATE_DIR", str(state))
    monkeypatch.setattr(common, "CONFIG_FILE", str(tmp_path / "config.json"))
    monkeypatch.setitem(main_app.CFG, "token", "")
    return SimpleNamespace(client=main_app.app.test_client(), state=state)


def _device(state_dir, name="测试机", role=None):
    """造一台配对设备，返回 (deviceId, 明文令牌)。"""
    got = pd.issue(str(state_dir), name=name)
    if role:
        data = pd._load(str(state_dir))
        data[got["deviceId"]]["role"] = role
        pd._save(str(state_dir), data)
    return got["deviceId"], got["token"]


# ── 控制台会话 ────────────────────────────────────────────────────────────

def test_normalize_fails_closed():
    """任何不认识的写法都必须落到 user —— 拼错 "Dev" 不能顺手变成开发者。"""
    assert roles.normalize("dev") == roles.ROLE_DEV
    assert roles.normalize(" DEV ") == roles.ROLE_DEV
    for bad in ("", None, "root", "admin", "developer", 0):
        assert roles.normalize(bad) == roles.ROLE_USER


def test_secret_lifecycle(state):
    """设口令 → 校验 → 换掉 → 清掉。口令本身绝不落盘。"""
    assert roles.has_secret(str(state)) is False
    assert roles.check_secret(str(state), "") is False, "没设过口令时，空串不能算通过"

    ok, msg = roles.set_secret(str(state), "ab")
    assert ok is False and "4" in msg

    ok, _ = roles.set_secret(str(state), "test1234")
    assert ok is True
    assert roles.has_secret(str(state)) is True
    assert roles.check_secret(str(state), "test1234") is True
    assert roles.check_secret(str(state), "test12345") is False

    raw = (state / "console_dev.json").read_text(encoding="utf-8")
    assert "test1234" not in raw, "口令明文被写进了 state 文件"
    assert roles.hash_secret("test1234") in raw

    roles.clear_secret(str(state))
    assert roles.has_secret(str(state)) is False


def test_role_is_memory_only(state):
    """角色不落盘：文件里只该有哈希，没有 role 字段。"""
    roles.set_secret(str(state), "test1234")
    data = json.loads((state / "console_dev.json").read_text(encoding="utf-8"))
    assert "role" not in data
    assert roles.console_role(True) == roles.ROLE_DEV
    assert roles.console_role(False) == roles.ROLE_USER


def test_broken_secret_file_does_not_lock_forever(state):
    """坏文件按"没设过口令"处理 —— 既不锁死，也不放开成开发者。"""
    (state / "console_dev.json").write_text("{不是 json", encoding="utf-8")
    assert roles.has_secret(str(state)) is False
    assert roles.check_secret(str(state), "anything") is False


# ── 设备角色（真边界） ────────────────────────────────────────────────────

def test_device_role_defaults_to_dev(state):
    """升级前签发的记录没有 role 字段 —— 缺省必须是 dev，否则升级即回退。"""
    did, _tok = _device(state)
    assert rg.device_role(str(state), did) == roles.ROLE_DEV


def test_device_role_explicit_user(state):
    did, _tok = _device(state, role="user")
    assert rg.device_role(str(state), did) == roles.ROLE_USER


def test_blocked_matrix(state):
    """dev 放行；user 只挡 DEV_ONLY；加法与只读端点谁都不挡。"""
    dev, _ = _device(state, name="开发机")
    usr, _ = _device(state, name="手机", role="user")

    assert rg.blocked("api_delete", str(state), dev) == (False, "")
    banned, why = rg.blocked("api_delete", str(state), usr)
    assert banned is True and "开发者" in why

    for ep in ("api_import", "api_upload_chunk", "api_upload_commit",
               "api_backup_list", "api_backup_export", "api_export_file"):
        assert rg.blocked(ep, str(state), usr) == (False, ""), ep


def test_unknown_device_is_dev(state):
    """认不出的 deviceId 不该被当成"降级"结果 —— 鉴权那关已经先拒了。"""
    assert rg.device_role(str(state), "不存在的id") == roles.ROLE_DEV


# ── 端到端：HTTP 403 ──────────────────────────────────────────────────────

def test_user_device_gets_403_on_delete(env):
    _did, usr_tok = _device(env.state, name="手机", role="user")
    r = env.client.post("/api/delete", json={"group": "x", "work": "y"},
                        environ_base=REMOTE, headers={"X-Token": usr_tok})
    assert r.status_code == 403, r.get_data(as_text=True)
    body = r.get_json()
    assert body["ok"] is False and "开发者" in body["message"]
    assert "X-Token" not in json.dumps(body), "拒绝回包不该回显凭据"


def test_dev_device_passes_gate(env):
    """开发者设备能穿过门禁；作品不存在时是 404（业务判定），不是 403。"""
    _did, dev_tok = _device(env.state, name="开发机", role="dev")
    r = env.client.post("/api/delete", json={"group": "x", "work": "y"},
                        environ_base=REMOTE, headers={"X-Token": dev_tok})
    assert r.status_code == 404, r.get_data(as_text=True)


def test_user_device_can_still_import(env):
    """加法端点不挡：挡掉等于把用户权限变成只读浏览器。"""
    _did, usr_tok = _device(env.state, name="手机", role="user")
    r = env.client.post("/api/import", json={},
                        environ_base=REMOTE, headers={"X-Token": usr_tok})
    assert r.status_code != 403, r.get_data(as_text=True)


def test_paired_device_before_upgrade_keeps_delete(env):
    """没有 role 字段的老设备（升级场景）必须还能删 —— 这是最重要的一条。"""
    _did, tok = _device(env.state, name="旧手机")
    assert "role" not in pd._load(str(env.state))[_did]
    r = env.client.post("/api/delete", json={"group": "x", "work": "y"},
                        environ_base=REMOTE, headers={"X-Token": tok})
    assert r.status_code == 404, r.get_data(as_text=True)


def test_loopback_still_free(env):
    """本机回环免鉴权是既有设计，与角色无关。"""
    _device(env.state, name="手机", role="user")
    assert env.client.post("/api/delete", json={}).status_code in (404, 400)
