"""从本机浏览器取出 E站 登录 cookie，写进项目根的 .eh_secrets.json（已在 gitignore 内）。

只读 e-hentai.org / exhentai.org 两个域下的三个字段，不碰其它站点。

    python scripts/eh_cookie.py            # 扫描并写盘（不打印值）
    python scripts/eh_cookie.py --show     # 同时打印 cookie 头（调试用）

为什么需要它：Archiver（官方整包下载）必须登录态，而登录态与 IP 封禁无关——
封禁期内浏览器打不开 E站，但**已经存在**的 cookie 仍可本地读出，不需要联网。
拿不到 cookie 时的兜底：浏览器 F12 → Application → Cookies → 手动抄
`ipb_member_id` / `ipb_pass_hash` / `igneous` 三个值，直接写进 .eh_secrets.json。
"""

import base64
import glob
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import urllib.parse

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(APP_DIR, ".eh_secrets.json")
WANT = ("ipb_member_id", "ipb_pass_hash", "igneous")
HOSTS = ("e-hentai.org", "exhentai.org", "forums.e-hentai.org")

BROWSERS = (
    ("Chrome", "AppData/Local/Google/Chrome/User Data"),
    ("Edge", "AppData/Local/Microsoft/Edge/User Data"),
    ("Brave", "AppData/Local/BraveSoftware/Brave-Browser/User Data"),
)


def _profiles():
    """列出所有带 cookie 库的浏览器 profile：[(浏览器, profile, 路径)]。"""
    home = os.path.expanduser("~")
    out = []
    for label, rel in BROWSERS:
        base = os.path.join(home, *rel.split("/"))
        if not os.path.isdir(base):
            continue
        for prof in sorted(os.listdir(base)):
            for sub in ("Network/Cookies", "Cookies"):
                p = os.path.join(base, prof, *sub.split("/"))
                if os.path.isfile(p):
                    out.append((label, prof, p))
    for p in glob.glob(os.path.join(home, "AppData/Roaming/Mozilla/Firefox/Profiles/*/cookies.sqlite")):
        out.append(("Firefox", os.path.basename(os.path.dirname(p)), p))
    return out


def _open_db(path):
    """浏览器在跑时 cookie 库被独占锁：先复制，复制不了就用 immutable 只读打开。"""
    try:
        tmp = os.path.join(tempfile.gettempdir(), "eh_ck_%d.db" % abs(hash(path)))
        shutil.copy2(path, tmp)
        con = sqlite3.connect(tmp)
        con.row_factory = sqlite3.Row
        return con, tmp
    except (OSError, sqlite3.Error):
        uri = "file:%s?immutable=1" % urllib.parse.quote(path.replace("\\", "/"))
        con = sqlite3.connect(uri, uri=True)
        con.row_factory = sqlite3.Row
        return con, ""


def _aes_key(local_state):
    """Chrome/Edge 的 cookie 密钥：Local State 里的 encrypted_key → DPAPI 解出。"""
    import win32crypt
    with open(local_state, "r", encoding="utf-8") as f:
        st = json.load(f)
    enc = base64.b64decode(st["os_crypt"]["encrypted_key"])
    blob = enc[5:] if enc[:5] == b"DPAPI" else enc
    return win32crypt.CryptUnprotectData(blob, None, None, None, 0)[1]


def _decrypt(val, key):
    """v10/v11 = AES-GCM；更早的是裸 DPAPI；v20 = App-Bound，本脚本解不了。"""
    import win32crypt
    from Crypto.Cipher import AES
    if val[:3] in (b"v10", b"v11"):
        nonce, body = val[3:15], val[15:]
        return AES.new(key, AES.MODE_GCM, nonce=nonce).decrypt_and_verify(body[:-16], body[-16:]).decode()
    if val[:3] == b"v20":
        raise RuntimeError("v20 App-Bound Encryption（Chrome/Edge 127+），无法解密")
    return win32crypt.CryptUnprotectData(val, None, None, None, 0)[1].decode()


def _local_state(path):
    """从 cookie 库路径向上找 `Local State`（在 User Data 根，不在 profile 里）。"""
    d = os.path.dirname(path)
    while d:
        cand = os.path.join(d, "Local State")
        if os.path.isfile(cand):
            return cand
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    raise RuntimeError("找不到 Local State")


def _grab_chromium(path):
    """取一个 Chromium 系 profile 里的 E站 cookie。"""
    key = _aes_key(_local_state(path))
    con, tmp = _open_db(path)
    try:
        rows = con.execute("SELECT host_key, name, encrypted_value, value FROM cookies "
                           "WHERE name IN ('ipb_member_id','ipb_pass_hash','igneous')").fetchall()
    finally:
        con.close()
        if tmp and os.path.isfile(tmp):
            os.remove(tmp)
    got = {}
    for r in rows:
        if not any(r["host_key"].lstrip(".").endswith(h) for h in HOSTS):
            continue
        try:
            val = _decrypt(r["encrypted_value"], key) if r["encrypted_value"] else (r["value"] or "")
        except Exception:                                     # noqa: BLE001
            continue
        if val:
            got.setdefault(r["name"], val)
    return got


def _grab_firefox(path):
    con, tmp = _open_db(path)
    try:
        rows = con.execute("SELECT host, name, value FROM moz_cookies "
                           "WHERE name IN ('ipb_member_id','ipb_pass_hash','igneous')").fetchall()
    finally:
        con.close()
        if tmp and os.path.isfile(tmp):
            os.remove(tmp)
    got = {}
    for r in rows:
        if any(r["host"].lstrip(".").endswith(h) for h in HOSTS) and r["value"]:
            got.setdefault(r["name"], r["value"])
    return got


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    show = "--show" in sys.argv
    profiles = _profiles()
    if not profiles:
        print("没找到任何浏览器的 cookie 库")
        return 1
    for label, prof, path in profiles:
        try:
            got = _grab_firefox(path) if label == "Firefox" else _grab_chromium(path)
        except Exception as e:                                # noqa: BLE001
            print("· %-8s %-10s 跳过：%s %s" % (label, prof, type(e).__name__, str(e)[:64]))
            continue
        if not got:
            print("· %-8s %-10s 无 E站 cookie" % (label, prof))
            continue
        print("✓ %-8s %-10s 取到 %s" % (label, prof, "、".join(sorted(got))))
        missing = [k for k in WANT if k not in got]
        if missing:
            print("    缺 %s —— 在浏览器打开 e-hentai.org 登录后再跑一次" % "、".join(missing))
        cookie = "; ".join("%s=%s" % (k, got[k]) for k in WANT if k in got)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump({"eh_cookie": cookie}, f, ensure_ascii=False, indent=1)
        print("    已写入 %s（%d 字节）" % (os.path.basename(OUT), len(cookie)))
        if show:
            print("    Cookie: %s" % cookie)
        return 0
    print("\n本机浏览器没有 E站 登录态。两条路：")
    print("  1) 解封后在浏览器登录一次 e-hentai.org，再跑本脚本")
    print("  2) F12 → Application → Cookies → 抄 ipb_member_id / ipb_pass_hash / igneous，")
    print('     手工建 .eh_secrets.json：{"eh_cookie": "ipb_member_id=…; ipb_pass_hash=…; igneous=…"}')
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
