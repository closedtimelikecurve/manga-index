# -*- coding: utf-8 -*-
"""重建随包运行时 `_app\\runtime\\`（embeddable CPython + 全部 pip 依赖）。

为什么需要这个脚本
------------------
`desktop/rt.py::find_python()` 在冻结态优先用 `APP_DIR\\runtime\\python.exe`
拉起 `app.py`。这个目录是 250 MB 的二进制产物，不进 git，所以任何人
（包括 CI、包括换台机器重新打包）都得能一条命令把它重建出来 —— 就是它。

产物
----
    runtime\
        python.exe  pythonw.exe  python313.dll  python313.zip  ...
        python313._pth          <- 手写，见下方 _write_pth
        Lib\\site-packages\\     <- 从 wheel 解出来的全部依赖
        UnRAR.exe               <- 可选，从本机 WinRAR 拷（或 --unrar 指定）
        msvcp140*.dll           <- 可选，从 System32 拷

用法
----
    python installer/prepare_runtime.py
    python installer/prepare_runtime.py --clean           # 先删旧目录
    python installer/prepare_runtime.py --unrar "C:\\path\\UnRAR.exe"
    python installer/prepare_runtime.py --no-native       # 不拷 VC 运行库

注意
----
* 只下 `--only-binary=:all:` 的 win_amd64/cp313 wheel，绝不在目标机上编译。
* `python313._pth` 里**不要**写 `import site`：写了会把这台机器的
  `%APPDATA%\\Python\\Python313\\site-packages` 拉进 sys.path，随包运行时
  就被本地环境污染了。
* `_pth` 的存在同时会关掉「脚本所在目录自动进 sys.path」，所以起服务不能
  靠 `runtime\\python.exe app.py` 直接跑，得让 `procs._spawn` 带 cwd +
  `app.py` 的绝对路径（它本来就是这么干的）。
"""
import argparse
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROG_DIR = os.path.dirname(HERE)
RT_DIR = os.path.join(PROG_DIR, "runtime")
SP_DIR = os.path.join(RT_DIR, "Lib", "site-packages")
DL_DIR = os.path.join(HERE, ".cache")

PY_VER = "3.13.7"
PY_TAG = "313"
EMBED_URL = ("https://www.python.org/ftp/python/%s/"
             "python-%s-embed-amd64.zip" % (PY_VER, PY_VER))

# 运行期真正需要的东西全在 requirements-runtime.txt 里锁死（含传递依赖）。
# 桌面壳自己的依赖（pywebview/pythonnet/pystray）由 PyInstaller 打进 exe，
# 不必出现在这里；pytest/ruff 之类开发依赖更不必。
REQ_FILE = os.path.join(HERE, "requirements-runtime.txt")

PTH = "python313.zip\n.\nLib\\site-packages\n"


def say(m):
    print(m, flush=True)


def download(url, dest):
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        say("  已存在 %s (%.1f MB)" % (os.path.basename(dest), os.path.getsize(dest) / 1048576))
        return dest
    say("  下载 %s" % url)
    req = urllib.request.Request(url, headers={"User-Agent": "index-installer/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)
    say("  -> %.1f MB" % (os.path.getsize(dest) / 1048576))
    return dest


def unpack_zip(zpath, dest):
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            z.extract(info, dest)


def unpack_wheel(whl, dest):
    """逐条目覆盖写。不用 extractall：多包共用目录时已存在会抛。"""
    with zipfile.ZipFile(whl) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            out = os.path.join(dest, info.filename)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(info) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst)


def pip_download(wheels):
    os.makedirs(wheels, exist_ok=True)
    cmd = [sys.executable, "-m", "pip", "download",
           "--only-binary=:all:", "--platform", "win_amd64",
           "--python-version", "3.13", "--implementation", "cp",
           "--no-cache-dir", "-d", wheels, "-r", REQ_FILE]
    enabled = [x.strip() for x in open(REQ_FILE, encoding="utf-8")
               if x.strip() and not x.strip().startswith("#")]
    say("  pip download（%d 条锁定依赖）..." % len(enabled))
    r = subprocess.run(cmd)
    if r.returncode != 0:
        raise SystemExit("pip download 失败（exit=%d）" % r.returncode)


def _parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clean", action="store_true", help="先删除已有 runtime\\")
    ap.add_argument("--unrar", default=None, help="UnRAR.exe 路径（默认找 WinRAR 安装位）")
    ap.add_argument("--no-native", action="store_true", help="不拷 msvcp140*.dll")
    return ap.parse_args()


def _unpack_all_wheels(wheels):
    """把 wheel 全部解到 site-packages（跳过非 headless 的 opencv）。"""
    os.makedirs(SP_DIR, exist_ok=True)
    n = 0
    for x in sorted(os.listdir(wheels)):
        if not x.endswith(".whl"):
            continue
        # 两个 opencv 变体只该留一份；保险起见再排一次非 headless 的
        if x.lower().startswith("opencv_python-"):
            say("  跳过 %s（用 headless）" % x)
            continue
        unpack_wheel(os.path.join(wheels, x), SP_DIR)
        n += 1
    say("  解了 %d 个 wheel" % n)


def _strip_junk():
    """清字节码缓存，以及 cv2 的样例/视频编解码器（面板只用 imread/Canny 这类）。"""
    for root, dirs, _files in os.walk(RT_DIR):
        for d in list(dirs):
            if d == "__pycache__":
                shutil.rmtree(os.path.join(root, d), ignore_errors=True)
                dirs.remove(d)
    for junk in (os.path.join(SP_DIR, "cv2", "samples"),
                 os.path.join(SP_DIR, "cv2", "data")):
        shutil.rmtree(junk, ignore_errors=True)
    cv2_dir = os.path.join(SP_DIR, "cv2")
    for fn in (os.listdir(cv2_dir) if os.path.isdir(cv2_dir) else []):
        if fn.startswith("opencv_videoio_ffmpeg"):
            os.remove(os.path.join(cv2_dir, fn))
            say("  删 %s（面板不走 videoio）" % fn)


def _find_unrar(explicit):
    if explicit:
        return explicit if os.path.exists(explicit) else None
    for c in (r"C:\Program Files\WinRAR\UnRAR.exe",
              r"C:\Program Files (x86)\WinRAR\UnRAR.exe"):
        if os.path.exists(c):
            return c
    return None


def _copy_native(a):
    """MSVC 运行库 + UnRAR：目标机不一定装了它们，随包最省事。"""
    if not a.no_native:
        sys32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
        for fn in ("msvcp140.dll", "msvcp140_1.dll"):
            s = os.path.join(sys32, fn)
            if os.path.exists(s):
                shutil.copy2(s, RT_DIR)
                say("  拷 %s" % fn)
            else:
                say("  ⚠ 缺 %s（OpenCV/onnxruntime 可能加载失败）" % fn)
    unrar = _find_unrar(a.unrar)
    if unrar:
        shutil.copy2(unrar, os.path.join(RT_DIR, "UnRAR.exe"))
        say("  拷 UnRAR.exe（%.0f KB）" % (os.path.getsize(unrar) / 1024))
    else:
        say("  ⚠ 没找到 UnRAR.exe（.rar/.cbr 封面将不可用；可用 --unrar 指定）")


def _self_check():
    exe = os.path.join(RT_DIR, "python.exe")
    total = sum(os.path.getsize(os.path.join(r, f))
                for r, _, fs in os.walk(RT_DIR) for f in fs)
    say("完成：%s  %.1f MB" % (exe, total / 1048576))
    say("自检：")
    r = subprocess.run([exe, "-c",
                        "import flask,PIL,numpy,cv2,waitress,rarfile,qrcode;"
                        "print('py',__import__('sys').version.split()[0],"
                        "'cv2',cv2.__version__,'numpy',numpy.__version__)"])
    return r.returncode


def main():
    a = _parse_args()
    if a.clean and os.path.isdir(RT_DIR):
        say("清空 %s" % RT_DIR)
        shutil.rmtree(RT_DIR, ignore_errors=True)
    os.makedirs(RT_DIR, exist_ok=True)
    os.makedirs(DL_DIR, exist_ok=True)

    say("[1/4] embeddable CPython %s" % PY_VER)
    zp = download(EMBED_URL, os.path.join(DL_DIR, "python-%s-embed-amd64.zip" % PY_VER))
    unpack_zip(zp, RT_DIR)

    say("[2/4] _pth（关 site、加 site-packages）")
    with open(os.path.join(RT_DIR, "python%s._pth" % PY_TAG), "w",
              encoding="utf-8", newline="\n") as f:
        f.write(PTH)

    say("[3/4] 依赖 wheel → Lib\\site-packages")
    wheels = os.path.join(DL_DIR, "wheels")
    pip_download(wheels)
    _unpack_all_wheels(wheels)
    _strip_junk()

    say("[4/4] 原生件")
    _copy_native(a)
    raise SystemExit(_self_check())


if __name__ == "__main__":
    main()
