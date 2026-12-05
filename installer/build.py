# -*- coding: utf-8 -*-
"""构建 Windows 安装包（Inno Setup）——把面板本体连同它需要的运行时一起打进去。

设计要点
--------
1. **不再要求用户先装 Python。** 打包版 `Index Desktop.exe` 只是个外壳，
   真正跑 `app.py` 的子进程由 `desktop/rt.py::find_python()` 拉起。3.9.50 起
   该函数优先用 `APP_DIR\\runtime\\python.exe`，所以安装包里塞一份
   embeddable CPython（3.13）+ 全部 pip 依赖，装完即用。

2. **目录布局不能变。** `desktop/shellenv.py::app_root()` 在冻结态取
   `dirname(sys.argv[0])`，且要求该目录里同时有 `app.py` 与 `VERSION`；
   `common.py` 又把文库根默认设成 `dirname(APP_DIR)`。因此：

       <安装目录>\\            <- 文库根：用户把社团目录扔这里
           _app\\             <- 程序目录
               Index Desktop.exe
               app.py  VERSION  config.json  meta.db
               runtime\\       <- 随包解释器 + 依赖 + UnRAR.exe
               panel\\ routes\\ services\\ static\\ ...

3. **载荷来源是公开快照**（默认 `<公开快照目录>\\_app`），不是主库：
   主库里有 N站/E站/wnacg 适配、真实 token、本机 config.json 与 meta.db，
   那些不该进发行包。公开快照本身已经被 `scripts/make_public_snapshot.py`
   洗过（token → 占位、`D:\\<文库根>` → `<文库根>`、私有站点适配剔除）。

4. 体积控制：`runtime\\` 里跳过 `__pycache__`；`tests/ android/ .github/
   .agents/` 不进包（源码仓的东西，用户用不上）。

用法
----
    python installer/build.py              # 全流程：打壳 → 铺载荷 → ISCC
    python installer/build.py --no-exe     # 复用 dist\\Index Desktop.exe
    python installer/build.py --no-iss     # 只铺载荷，不编译
    python installer/build.py --source D:\\somewhere\\_app

产物
----
    installer\\out\\Index-Setup-<版本>.exe
    installer\\stage\\_app\\...            （载荷，可单独 Inspect）
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROG_DIR = os.path.dirname(HERE)                      # ...\_app
STAGE_DIR = os.path.join(HERE, "stage")
PAYLOAD_DIR = os.path.join(STAGE_DIR, "_app")
OUT_DIR = os.path.join(HERE, "out")
ISS = os.path.join(HERE, "index.iss")
LANG_FILE = os.path.join(HERE, "languages", "ChineseSimplified.isl")
EXE_NAME = "Index Desktop.exe"

def _guess_source():
    """猜载荷来源：优先公开快照，其次主库本身。"""
    parent = os.path.dirname(PROG_DIR)                 # ...\index
    cands = [
        os.path.join(parent, "index-public", "_app"),   # 与主库平级
        os.path.join(os.path.dirname(parent), "index-public", "_app"),
        PROG_DIR,                                       # 直接用主库（会带上私有适配）
    ]
    for c in cands:
        if os.path.isdir(c) and os.path.exists(os.path.join(c, "app.py")):
            return c
    return PROG_DIR


DEFAULT_SOURCE = os.environ.get("INDEX_PUBLIC_DIR") or _guess_source()

# 不进安装包：源码仓/开发用的东西
SKIP_DIRS = {"tests", "android", ".github", ".agents", ".git", "__pycache__",
             ".pytest_cache", ".idea", ".venv", "build", "dist", "runtime",
             "installer", "app_releases", "backups", "_cache", "_state",
             "_logs", "_inbox", "_rescue", "ilD", ".workbuddy", ".zcode"}
# 不进安装包：本机状态与密钥（公开快照里本来也没有，主库直构时兜底）
SKIP_FILES = {"config.json", "meta.db", "meta.db-wal", "meta.db-shm",
              ".nh_secrets.json", ".eh_secrets.json", "mutate.lock"}
SKIP_PREFIXES = ("pending_", "jm_id_map", "crawl_list_", "crawl_log")


def say(msg):
    print(msg, flush=True)


def read_version(src):
    p = os.path.join(src, "VERSION")
    if os.path.exists(p):
        with open(p, "r", encoding="utf-8") as f:
            v = f.read().strip()
        if v:
            return v
    raise SystemExit("源目录里没有 VERSION：%s" % src)


def _wanted(rel):
    parts = rel.replace("\\", "/").split("/")
    if any(p in SKIP_DIRS for p in parts[:-1]):
        return False
    if parts[-1] in SKIP_FILES:
        return False
    if parts[-1].endswith((".pyc", ".pyo")):
        return False
    return not parts[-1].startswith(SKIP_PREFIXES)


def copy_tree(src, dst, skip=()):
    """把 src 逐文件铺到 dst；返回 (文件数, 字节数)。"""
    n = 0
    total = 0
    for root, dirs, files in os.walk(src):
        rel_root = os.path.relpath(root, src)
        rel_root = "" if rel_root == "." else rel_root
        dirs[:] = [d for d in dirs
                   if d not in SKIP_DIRS and not d.startswith((".git",))]
        for fn in files:
            rel = os.path.join(rel_root, fn) if rel_root else fn
            if rel in skip or not _wanted(rel):
                continue
            s = os.path.join(root, fn)
            d = os.path.join(dst, rel)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copy2(s, d)
            n += 1
            try:
                total += os.path.getsize(d)
            except OSError:
                pass
    return n, total


def tracked_files(src):
    """有 git 就用 git ls-files（只发跟踪文件），否则退化成全量遍历。"""
    try:
        out = subprocess.run(["git", "ls-files"], cwd=src, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, timeout=120)
        if out.returncode == 0:
            names = [x.decode("utf-8", "replace").strip() for x in out.stdout.splitlines()]
            names = [x for x in names if x]
            if names:
                return names
    except (OSError, subprocess.SubprocessError) as e:
        say("  git ls-files 不可用（%s），退化为全量遍历" % e)
    return None


def stage_source(src):
    """把应用本体铺到 stage\\_app（不含 runtime 与外壳 exe）。"""
    names = tracked_files(src)
    n = 0
    total = 0
    if names is None:
        return copy_tree(src, PAYLOAD_DIR)
    for rel in names:
        rel = rel.replace("/", os.sep)
        if not _wanted(rel):
            continue
        s = os.path.join(src, rel)
        if not os.path.isfile(s):
            continue
        d = os.path.join(PAYLOAD_DIR, rel)
        os.makedirs(os.path.dirname(d), exist_ok=True)
        shutil.copy2(s, d)
        n += 1
        total += os.path.getsize(d)
    return n, total


def copy_runtime(src):
    """随包解释器：整棵 runtime\\ 铺进去，但去掉 __pycache__。

    runtime\\ 是构建产物（不入库），所以公开快照里没有它；按
    「源目录 → 本程序目录」的顺序找，主库那份才是权威。
    """
    rt_src = None
    for cand in (os.path.join(src, "runtime"), os.path.join(PROG_DIR, "runtime")):
        if os.path.isdir(cand):
            rt_src = cand
            break
    if rt_src is None:
        raise SystemExit("找不到 runtime\\（先在主库跑 installer/prepare_runtime.py）")
    rt_dst = os.path.join(PAYLOAD_DIR, "runtime")
    n = 0
    total = 0
    for root, dirs, files in os.walk(rt_src):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        rel_root = os.path.relpath(root, rt_src)
        rel_root = "" if rel_root == "." else rel_root
        for fn in files:
            if fn.endswith((".pyc", ".pyo")):
                continue
            s = os.path.join(root, fn)
            d = os.path.join(rt_dst, rel_root, fn)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copy2(s, d)
            n += 1
            total += os.path.getsize(d)
    return n, total


def build_exe():
    """用 PyInstaller 重打桌面外壳（onefile，约 13 MB）。"""
    spec = os.path.join(PROG_DIR, "desktop", "AppShell.spec")
    say("[1/4] PyInstaller 构建 %s" % EXE_NAME)
    cmd = [sys.executable, "-m", "PyInstaller", spec, "--noconfirm",
           "--distpath", os.path.join(PROG_DIR, "dist"),
           "--workpath", os.path.join(PROG_DIR, "build", "shell")]
    t0 = time.time()
    r = subprocess.run(cmd, cwd=PROG_DIR)
    if r.returncode != 0:
        raise SystemExit("PyInstaller 失败（exit=%d）" % r.returncode)
    say("      %.1fs" % (time.time() - t0))


def find_iscc():
    for p in (os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Inno Setup 6", "ISCC.exe"),
              r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
              r"C:\Program Files\Inno Setup 6\ISCC.exe"):
        if p and os.path.exists(p):
            return p
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return found
    raise SystemExit("找不到 ISCC.exe（装 Inno Setup 6）")


def write_vars(ver, src):
    """给 index.iss 生成 vars.iss：路径写绝对形式，省得命令行 /D 传空格。"""
    def q(p):
        return '"' + os.path.abspath(p).replace("\\", "\\\\") + '"'
    lines = [
        "; 由 installer/build.py 生成，不要手改（每次构建都会覆盖）",
        "#define MyAppVersion \"%s\"" % ver,
        "#define StageDir %s" % q(STAGE_DIR),
        "#define SourceRoot %s" % q(PROG_DIR),
        "#define LangFile %s" % q(LANG_FILE),
        "#define SrcDir %s" % q(src),
        "",
    ]
    # 带 BOM：Inno 的预处理器没有 BOM 时按 ANSI 读，中文注释会乱码
    with open(os.path.join(HERE, "vars.iss"), "w", encoding="utf-8-sig") as f:
        f.write("\n".join(lines))
    return os.path.join(HERE, "vars.iss")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def _parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default=os.environ.get("INDEX_PUBLIC_DIR", DEFAULT_SOURCE),
                    help="载荷来源目录（默认公开快照 <公开快照目录>\\_app）")
    ap.add_argument("--no-exe", action="store_true", help="不重打外壳，复用 dist\\Index Desktop.exe")
    ap.add_argument("--no-iss", action="store_true", help="只铺载荷，不跑 ISCC")
    a = ap.parse_args()
    src = os.path.abspath(a.source)
    if not os.path.isdir(src):
        raise SystemExit("载荷源目录不存在：%s\n（先用 scripts/make_public_snapshot.py 生成快照，"
                         "或用 --source 指主库）" % src)
    return a, src


def _apk_dir(src):
    """安卓客户端 APK：有就带上，面板 /app-releases/ 才能派发。"""
    for cand in (os.path.join(src, "app_releases"), os.path.join(PROG_DIR, "app_releases")):
        if not os.path.isdir(cand):
            continue
        apks = sorted(x for x in os.listdir(cand) if x.lower().endswith(".apk"))
        if apks:
            return cand, apks
    return None, []


def _copy_apks(src):
    apk_dir, apks = _apk_dir(src)
    if not apks:
        say("      APK      无（跳过）")
        return
    dst_dir = os.path.join(PAYLOAD_DIR, "app_releases")
    os.makedirs(dst_dir, exist_ok=True)
    for x in apks:
        s = os.path.join(apk_dir, x)
        shutil.copy2(s, os.path.join(dst_dir, x))
        say("      APK      %s / %.1f MB" % (x, os.path.getsize(s) / 1048576))


def _stage_payload(src):
    """铺载荷：应用本体 + runtime + 外壳 exe + APK + 示例配置。返回外壳路径。"""
    exe_src = os.path.join(PROG_DIR, "dist", EXE_NAME)
    say("[2/4] 铺载荷 → %s" % PAYLOAD_DIR)
    if os.path.isdir(STAGE_DIR):
        shutil.rmtree(STAGE_DIR)
    os.makedirs(PAYLOAD_DIR, exist_ok=True)
    n1, b1 = stage_source(src)
    say("      应用本体 %d 文件 / %.1f MB" % (n1, b1 / 1048576))
    n2, b2 = copy_runtime(src)
    say("      运行时   %d 文件 / %.1f MB" % (n2, b2 / 1048576))
    shutil.copy2(exe_src, os.path.join(PAYLOAD_DIR, EXE_NAME))
    say("      外壳     %s / %.1f MB" % (EXE_NAME, os.path.getsize(exe_src) / 1048576))
    _copy_apks(src)
    # 开箱即用：塞一份示例配置，用户照它改就行（真 config.json 首次运行自动生成）
    cfg_example = os.path.join(src, "config.example.json")
    if os.path.exists(cfg_example):
        shutil.copy2(cfg_example, os.path.join(PAYLOAD_DIR, "config.example.json"))
    return exe_src


def _compile(ver, src):
    """跑 ISCC，返回产物路径。"""
    iss = find_iscc()
    say("[3/4] ISCC: %s" % iss)
    os.makedirs(OUT_DIR, exist_ok=True)
    write_vars(ver, src)
    t0 = time.time()
    r = subprocess.run([iss, "/Qp", "/O" + OUT_DIR, ISS])
    if r.returncode != 0:
        raise SystemExit("ISCC 失败（exit=%d）" % r.returncode)
    out = os.path.join(OUT_DIR, "Index-Setup-%s.exe" % ver)
    if not os.path.exists(out):
        cands = sorted(x for x in os.listdir(OUT_DIR) if x.lower().endswith(".exe"))
        if cands:
            out = os.path.join(OUT_DIR, cands[-1])
    say("[4/4] 完成 %.1fs" % (time.time() - t0))
    return out


def main():
    a, src = _parse_args()
    ver = read_version(src)
    say("载荷源：%s" % src)
    say("版本  ：%s" % ver)
    if not a.no_exe:
        build_exe()
    elif not os.path.exists(os.path.join(PROG_DIR, "dist", EXE_NAME)):
        raise SystemExit("--no-exe 但 dist\\%s 不存在" % EXE_NAME)
    _stage_payload(src)
    if a.no_iss:
        say("[3/4] 跳过 ISCC（--no-iss）")
        return
    out = _compile(ver, src)
    if os.path.exists(out):
        say("      产物 %s" % out)
        say("      体积 %.1f MB" % (os.path.getsize(out) / 1048576))
        say("      SHA256 %s" % sha256(out))


if __name__ == "__main__":
    main()
