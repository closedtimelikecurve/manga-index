# -*- coding: utf-8 -*-
"""扫码配对端点（探测 / 二维码 / 凭据兑换 / 身份挑战 / 设备管理）的 HTTP 语义。

来由：`routes/pair.py` 首次进变异测试，56 个变异体存活 31 个（45%）。服务层
（`pair_tickets` / `pair_devices` / `pair_target`）各自有测试，但**这条路由自己的
组装逻辑没有判据**——而它正好是"手机能不能连上、连上的是不是这台机器"的那一层：

- `ticket = body.get("p") or body.get("ticket")` 写成 `and`：APP 用别名传票据时
  `str(None)` 变成 `"None"`，兑换永远回「无效的二维码」；
- 三处状态回执 `ok: False` 翻成 `True`：过期/已用/无效都回"成功"，APP 拿着空令牌继续；
- `hasMainToken` / `ports` / `loopback` 的 `or` 写成 `and`：状态页把"有主令牌"报成没有、
  端口候选清空、本机回环认不出来——配对按钮直接变灰；
- `_port()` 的 `(request.host or "")` 写 `and`：页面端口永远被忽略，二维码指向 8766
  （本机 8765 只绑回环，手机连不上）。
"""
import os
import sys

import pytest

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)

import app  # noqa: E402
import common  # noqa: E402
from routes import pair as rp  # noqa: E402
from services import pair_devices, pair_target, pair_tickets, server_identity  # noqa: E402


def _client():
    return app.app.test_client()


def _target(**kw):
    base = {"url": "http://192.168.1.5:8766", "ok": True, "reason": "",
            "source": "lan", "tunnels": [], "candidates": [], "ports": [8766]}
    base.update(kw)
    return base


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setitem(app.CFG, "token", "")
    monkeypatch.setitem(app.CFG, "port", 8766)
    monkeypatch.setitem(app.CFG, "pair_url", "")
    monkeypatch.setitem(app.CFG, "pair_ticket_ttl", None)
    monkeypatch.setattr(pair_target, "detect", lambda *a, **k: _target())
    monkeypatch.setattr(pair_target, "is_loopback_host", lambda h: h.startswith("127."))
    monkeypatch.setattr(pair_tickets, "clamp_ttl", lambda v: 120)
    monkeypatch.setattr(pair_tickets, "issue",
                        lambda d, ttl=120, ip="": {"ticket": "tk", "expiresIn": ttl})
    monkeypatch.setattr(pair_tickets, "claim",
                        lambda d, t, ip="": ("ok", {}) if t else ("bad", {}))
    monkeypatch.setattr(pair_devices, "issue",
                        lambda d, name="", machine="", known_token="":
                        {"token": "dev-abc", "deviceId": "d1", "name": name, "reused": False})
    monkeypatch.setattr(pair_devices, "list_devices", lambda d: [{"id": "d1", "name": "手机"}])
    monkeypatch.setattr(pair_devices, "revoke", lambda d, i: i == "d1")
    monkeypatch.setattr(server_identity, "fingerprint", lambda d: "FP")
    monkeypatch.setattr(server_identity, "secret", lambda d: "sk-1")
    monkeypatch.setattr(server_identity, "attest", lambda d, n: "proof-" + n)
    return tmp_path


# ---------------- 端口与目标探测 ----------------

def test_port_uses_page_host_port(env):
    """页面地址带端口时以它为准（本机 8765 只绑回环，但反代后面可能就是这个端口）。"""
    with app.app.test_request_context("/", headers={"Host": "1.2.3.4:9000"}):
        assert rp._port() == 9000


@pytest.mark.parametrize("cfg", [0, -5, "abc", None])
def test_port_falls_back_when_config_is_unusable(env, cfg):
    """配置里的端口非法（0/负数/非数字）必须回落 8766，不能把它编进二维码。"""
    common.CFG["port"] = cfg

    with app.app.test_request_context("/", headers={"Host": "example.com"}):
        assert rp._port() == 8766


def test_target_passes_host_and_pair_url(env, monkeypatch):
    """探测必须拿到真实 Host 与配置里的 pair_url，否则隧道场景选不出可达地址。"""
    seen = {}
    monkeypatch.setattr(pair_target, "detect",
                        lambda *a, **k: seen.update(args=a, kw=k) or _target())
    common.CFG["pair_url"] = "https://box.ts.net"

    with app.app.test_request_context("/", headers={"Host": "example.com:8766"}):
        rp._target()

    assert seen["args"][1] == "example.com:8766", seen
    assert seen["args"][2] == "https://box.ts.net", seen


# ---------------- /api/pair/info ----------------

def test_info_reports_state(env):
    common.CFG["token"] = "bks-main"

    body = _client().get("/api/pair/info").get_json()

    assert body["ok"] is True, body
    assert body["hasMainToken"] is True, body
    assert body["ports"] == [8766], body
    assert body["ticketTtl"] == 120 and body["fingerprint"] == "FP", body
    assert "token" not in body, "info 又把主令牌吐出来了"


def test_info_has_no_main_token_when_unset(env):
    common.CFG["token"] = ""

    body = _client().get("/api/pair/info").get_json()

    assert body["hasMainToken"] is False, body


def test_info_loopback_uses_request_host(env, monkeypatch):
    """回环标记看的是"当前页面地址"——参数被清空就永远认不出本机。"""
    seen = []
    monkeypatch.setattr(pair_target, "is_loopback_host", lambda h: seen.append(h) or True)

    _client().get("/api/pair/info")

    assert seen and seen[0], seen


def test_info_secure_follows_target_url(env, monkeypatch):
    """secure 判的是**二维码里的地址**（手机真正要连的那个），不是当前页面。"""
    monkeypatch.setattr(pair_target, "detect",
                        lambda *a, **k: _target(url="https://box.ts.net", source="tunnel:ts"))

    body = _client().get("/api/pair/info").get_json()

    assert body["secure"] is True and body["link"] == "https", body


# ---------------- /api/pair/qr ----------------

def test_qr_refuses_without_reachable_address(env, monkeypatch):
    monkeypatch.setattr(pair_target, "detect",
                        lambda *a, **k: _target(url="", ok=False, reason="no_tunnel"))

    r = _client().get("/api/pair/qr")

    body = r.get_json()
    assert r.status_code == 409 and body["ok"] is False, (r.status_code, body)
    assert body["reason"] == "no_tunnel", body


def test_qr_without_qrcode_library_is_500(env, monkeypatch):
    """没装 qrcode 时要说清"缺库"，不能回一个空 svg 让前端白屏。"""
    monkeypatch.setitem(sys.modules, "qrcode", None)

    r = _client().get("/api/pair/qr")

    body = r.get_json()
    assert r.status_code == 500 and body["ok"] is False, (r.status_code, body)
    assert "qrcode" in body["message"], body


def _fake_qrcode(monkeypatch, captured):
    """把 qrcode 换成记录 payload 的假实现（真库未安装也能走成功路径）。"""
    import types

    class _Img:
        def save(self, buf):
            buf.write(b"<svg>fake</svg>")

    def make(payload, **kw):
        captured["payload"] = payload
        return _Img()

    mod = types.SimpleNamespace(make=make, image=types.SimpleNamespace(
        svg=types.SimpleNamespace(SvgPathImage=object)))
    monkeypatch.setitem(sys.modules, "qrcode", mod)
    monkeypatch.setitem(sys.modules, "qrcode.image.svg", mod.image.svg)
    return mod


def test_qr_payload_has_ticket_not_token(env, monkeypatch):
    """二维码里只能有 {地址, 票据}：放主令牌等于拍一张照就永久拿到读写权。"""
    captured = {}
    _fake_qrcode(monkeypatch, captured)
    common.CFG["token"] = "bks-main-secret"

    body = _client().get("/api/pair/qr").get_json()

    assert body["ok"] is True and body["svg"] == "<svg>fake</svg>", body
    assert body["expiresIn"] == 120 and body["url"] == "http://192.168.1.5:8766", body
    assert captured["payload"] == '{"i":"http://192.168.1.5:8766","p":"tk"}', captured
    assert "bks-main" not in captured["payload"], captured


# ---------------- /api/pair/claim ----------------

def test_claim_expired_is_410(env, monkeypatch):
    monkeypatch.setattr(pair_tickets, "claim", lambda d, t, ip="": ("expired", {}))

    r = _client().post("/api/pair/claim", json={"p": "tk"})

    body = r.get_json()
    assert r.status_code == 410 and body["ok"] is False, (r.status_code, body)
    assert body["reason"] == "expired", body


def test_claim_used_is_409(env, monkeypatch):
    monkeypatch.setattr(pair_tickets, "claim", lambda d, t, ip="": ("used", {}))

    r = _client().post("/api/pair/claim", json={"p": "tk"})

    body = r.get_json()
    assert r.status_code == 409 and body["ok"] is False, (r.status_code, body)


def test_claim_unknown_is_400(env, monkeypatch):
    monkeypatch.setattr(pair_tickets, "claim", lambda d, t, ip="": ("bad", {}))

    r = _client().post("/api/pair/claim", json={"p": "tk"})

    body = r.get_json()
    assert r.status_code == 400 and body["ok"] is False, (r.status_code, body)


@pytest.mark.parametrize("payload,ticket", [
    ({"p": "tk"}, "tk"),
    ({"ticket": "tk"}, "tk"),
])
def test_claim_accepts_ticket_aliases(env, monkeypatch, payload, ticket):
    """`p` 与 `ticket` 两个字段名都认（老版 APP 用后者）；写成 `and` 会传 "None"。"""
    seen = {}
    monkeypatch.setattr(pair_tickets, "claim",
                        lambda d, t, ip="": seen.update(ticket=t) or ("ok", {}))

    body = _client().post("/api/pair/claim", json=payload).get_json()

    assert body["ok"] is True, body
    assert seen["ticket"] == ticket, seen


@pytest.mark.parametrize("payload,field,value", [
    ({"n": "手机A"}, "name", "手机A"),
    ({"name": "手机A"}, "name", "手机A"),
    ({"m": "machine-1"}, "machine", "machine-1"),
    ({"machine": "machine-1"}, "machine", "machine-1"),
    ({"t": "dev-old"}, "known", "dev-old"),
    ({"knownToken": "dev-old"}, "known", "dev-old"),
])
def test_claim_forwards_device_fields(env, monkeypatch, payload, field, value):
    """机器码与已有令牌要原样递下去——丢了就变成"重装即新增设备"（设备列表越堆越多）。"""
    seen = {}

    def issue(d, name="", machine="", known_token=""):
        seen.update(name=name, machine=machine, known=known_token)
        return {"token": "dev-abc", "deviceId": "d1", "name": name, "reused": False}

    monkeypatch.setattr(pair_devices, "issue", issue)

    body = _client().post("/api/pair/claim", json=dict(payload, p="tk")).get_json()

    assert body["ok"] is True, body
    assert seen[field] == value, seen


def test_claim_returns_token_and_secret(env):
    body = _client().post("/api/pair/claim", json={"p": "tk"}).get_json()

    assert body["ok"] is True and body["token"] == "dev-abc", body
    assert body["deviceId"] == "d1" and body["sk"] == "sk-1", body
    assert body["reused"] is False, body


# ---------------- /api/pair/attest ----------------

@pytest.mark.parametrize("nonce,code", [
    ("x" * 8, 200), ("x" * 128, 200), ("x" * 7, 400), ("x" * 129, 400), ("", 400),
])
def test_attest_nonce_bounds(env, nonce, code):
    r = _client().post("/api/pair/attest", json={"n": nonce})

    assert r.status_code == code, (len(nonce), r.status_code)
    if code == 400:
        assert r.get_json()["ok"] is False, r.get_json()


def test_attest_accepts_nonce_alias(env):
    """`nonce` 是全名字段（新版 APP 用）；只说 `n` 会让挑战永远 400。"""
    body = _client().post("/api/pair/attest", json={"nonce": "abcdefgh"}).get_json()

    assert body["ok"] is True and body["proof"] == "proof-abcdefgh", body
    assert body["fingerprint"] == "FP", body


# ---------------- 设备列表与吊销 ----------------

def test_devices_list(env):
    body = _client().get("/api/pair/devices").get_json()

    assert body["ok"] is True and body["devices"] == [{"id": "d1", "name": "手机"}], body


def test_revoke_missing_is_404(env):
    r = _client().delete("/api/pair/devices/不存在")

    body = r.get_json()
    assert r.status_code == 404 and body["ok"] is False, (r.status_code, body)


def test_revoke_ok(env):
    r = _client().delete("/api/pair/devices/d1")

    assert r.status_code == 200 and r.get_json()["ok"] is True, r.get_json()


# ---------------- 无 body 的 POST ----------------

@pytest.mark.parametrize("path,code", [("/api/pair/claim", 400), ("/api/pair/attest", 400)])
def test_post_without_body_returns_json(env, path, code):
    """去掉 `get_json(silent=True)` 的 silent：无 body 的 POST 抛 415 的 HTML 页。"""
    r = _client().post(path)

    body = r.get_json()
    assert r.status_code == code and body is not None, (path, r.status_code, r.data[:80])
    assert body["ok"] is False, body


# ---------------- ROUTES ----------------

def test_routes_table(env):
    """六条端点与锁语义。注意 `register` 目前**没有**接 `mutating`——撤销设备不碰文库文件，
    所以行为是对的，但表里的 `True` 与实现不一致（见 CHANGELOG）。"""
    flags = {(m, rule): is_mut for m, rule, _fn, is_mut in rp.ROUTES}

    assert flags == {
        ("get", "/api/pair/info"): False,
        ("get", "/api/pair/qr"): False,
        ("post", "/api/pair/claim"): False,
        ("post", "/api/pair/attest"): False,
        ("get", "/api/pair/devices"): False,
        ("delete", "/api/pair/devices/<device_id>"): True,
    }, flags
