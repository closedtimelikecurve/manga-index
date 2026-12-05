# -*- coding: utf-8 -*-
"""变异测试器：故意把代码改错，看测试能不能发现。

**为什么需要它。** 删档事故之后做过一次手工变异：把修复回滚成事故代码，813 个测试
全绿一条没红。覆盖率回答不了这个问题（那两行代码 100% 被执行到了），只有"改错一行
看测试红不红"能回答。本脚本把这件事自动化。

**怎么变异。** AST 定位 + 行内文本替换（不走 `ast.unparse`：那会把整个文件重排、
注释全丢，出问题难比对）。只做四类语义明确、误报少的：

    == ↔ !=      < ↔ >=      > ↔ <=      (比较运算符取反)
    and ↔ or                              (布尔连接词互换)
    not x → x                             (去掉取反)
    True ↔ False                          (常量翻转)

链式表达式逐符变异：`a or b or c` 出 2 个变异体、`a < b < c` 出 2 个，不再整条跳过。

**全面体检（本文件自身的可信度）。** 之前几轮变异跑出来的分数有几处
"说的不是它实际做的"，逐条修掉，每条都有对应的自测：

1. **没做基线校验**：测试集一起手就是红的（哪怕红的用例跟被测模块无关），每个变异体
   都"被杀死" → 假的 100%。现在先空跑一次基线，不绿直接拒绝开工。
2. **解释器没装 pytest**：`systematic` 用 `sys.executable`，而本机 PATH 上第一个
   `python` 就没有 pytest，`python -m pytest` 失败同样是"非 0"，于是 90 个变异体全部
   "被杀死"。现在启动前先验 `python -m pytest --version`，不通过就报清楚。
3. **退出码只分 0/非 0**：`pytest` 的 2/3/4/5 分别是"收集期报错/内部错误/用法错误/
   一个测试都没收集到"。后三种是**环境坏了**，不是"测试发现了错误"，现在直接中止整轮
   （退出码 5 尤其阴：`--tests` 写个空文件就能凑出 100%）。
4. **并发无锁**：两个终端同时跑（或跑变异时顺手 `pytest tests/`，自测里会调
   `main()`）都会走到 `recover_leftovers()`，把对方正在用的 `.mutbak` 还原并删掉，
   对方最后 `FileNotFoundError`，源码可能永久停在变异态。现在有独占文件锁。
5. **`.pyc` 陈旧**：字节码有效性只看 `(mtime 秒, 源文件大小)`。`==`→`!=` 长度不变，
   同一秒内的下一个变异体会复用上一个的字节码 —— 测的是**别的变异体**。现在每次
   变异前删掉该模块的 `.pyc`，还原后再删一次（不让变异字节码留在仓库里）。
6. **测试集根本没加载被测模块**：所有变异体都存活，报告却说"改错了测试也不会红"，
   看着像测试差、其实是没跑。基线条用 `sys.modules` 反查模块是否真被导入。

**安全第一。** 它要临时改写仓库里的源码，所以有四重保护：

1. 每个变异体写盘前把原文件复制成 `*.mutbak`；
2. `try/finally` 里无条件还原，还原后校验 sha1 与原始一致；
3. 启动时先扫一遍残留的 `.mutbak`——上次被 Ctrl-C 打断留下的，自动还原再开工
   （只在拿到锁之后做，别人的活备份一概不碰）；
4. 独占锁 `mutate.lock`（已 gitignore）：第二个进程直接拒绝，不会去动别人的现场。

**跑之前必须停掉面板服务**：源码 mtime 一变，重启/重扫可能把变异代码加载进去。
脚本会探测 8766 端口，在跑就拒绝执行。

用法：

    python scripts/mutate.py --module services/identity.py \\
        --tests tests/test_variant_fold.py tests/test_bare_term_identity.py --limit 20

    python scripts/mutate.py --module services/manage.py --list      # 只看有多少变异点
"""
import argparse
import ast
import glob
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKUP_EXT = ".mutbak"
LOCK_PATH = os.path.join(ROOT, "mutate.lock")
PROBE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mutate_probe.py")
PY = sys.executable

# 残留备份扫描时跳过的目录：那里不会有 .py 变异体，扫进去只是白花时间。
SKIP_DIRS = {".git", ".venv", "__pycache__", ".pytest_cache", ".idea", "node_modules", "android",
             "build-tools", "dist", "backups", "_cache", "_inbox", "_logs", "_state", "_rescue"}

OP_FLIP = {ast.Eq: ("==", "!="), ast.NotEq: ("!=", "=="), ast.Lt: ("<", ">="),
           ast.GtE: (">=", "<"), ast.Gt: (">", "<="), ast.LtE: ("<=", ">")}

# pytest 退出码 → 判定。1 = 有用例红了（真杀死）；2 = 收集期报错（多见于变异把模块
# 顶层改崩），也算杀死但单独计数；3/4/5 是环境/参数坏了，必须中止而不是记成杀死。
PYTEST_KILLED, PYTEST_IMPORT_KILLED = 1, 2
PYTEST_INFRA = {3: "pytest 内部错误", 4: "pytest 用法错误（参数/解释器不对）",
                5: "一个测试都没收集到（--tests 写错或文件是空的）"}

# 被测模块在 import 期崩掉的证据。这类情况 pytest 给 3/4，看着像"环境坏了"，
# 实际是**测试真的发现了错误**——模块级 `CFG = load_config()` 被改坏时整轮会被误中止。
IMPORT_CRASH_MARKS = ("ImportError while loading conftest", "ERROR collecting",
                      "ImportError while importing test module", "errors during collection")


class InfraError(Exception):
    """环境坏了，这一轮分数全不可信 —— 必须中止，不能记成"杀死"。"""


def _sha1(path):
    with open(path, "rb") as f:
        return hashlib.sha1(f.read()).hexdigest()


class _Lock:
    """独占锁：进程一死内核自动释放（不靠 pid 判断，也就没有"僵尸锁"）。"""

    def __init__(self, path=None, note=""):
        self.path, self.note, self.fh = path or LOCK_PATH, note, None

    def _try(self):
        fh = open(self.path, "a+", encoding="utf-8")
        try:
            fh.seek(1024)                        # 锁在远离抬头的位置：Windows 下锁住的字节
            if os.name == "nt":                  # 别的句柄既写不进也读不出，抬头就写不了
                import msvcrt
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.seek(0)
            holder = fh.read().strip()
            fh.close()
            return None, holder
        return fh, ""

    def acquire(self):
        """拿到锁返回 None，被别人占着返回对方留下的说明。"""
        fh, holder = self._try()
        if fh is None:
            return holder or "(无内容)"
        fh.seek(0)
        fh.truncate()
        fh.write("pid=%d since=%s %s\n" % (os.getpid(), time.strftime("%H:%M:%S"), self.note))
        fh.flush()
        self.fh = fh
        return None

    def release(self):
        if self.fh is not None:
            self.fh.close()          # 关句柄即解锁
            self.fh = None

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *exc):
        self.release()
        return False


def recover_leftovers():
    """上次被打断留下的备份 → 先还原，否则会拿变异代码继续跑。返回还原过的文件。

    **只在持有锁时调用**：否则会去还原别人正在用的备份（前的踩法）。
    """
    fixed = []
    for bak in glob.glob(os.path.join(ROOT, "**", "*" + BACKUP_EXT), recursive=True):
        if any(part in SKIP_DIRS for part in os.path.relpath(bak, ROOT).split(os.sep)[:-1]):
            continue
        orig = bak[: -len(BACKUP_EXT)]
        shutil.copy2(bak, orig)
        os.remove(bak)
        fixed.append(os.path.relpath(orig, ROOT))
    if fixed:
        print("发现上次中断留下的备份，已自动还原：%s" % ", ".join(fixed))
    return fixed


def port_busy(port=8766):
    with socket.socket() as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _char_col(line, byte_col):
    """`ast` 的 col_offset 是 **UTF-8 字节**偏移，`str` 切片要的是**字符**偏移。

    修：此前直接 `line[node.col_offset:node.end_col_offset]` 切片，行内只要有中文
    （本项目注释/字符串里遍地都是）偏移就整体错位，`old not in seg` 判定失败 → 该变异点
    被**静默跳过**，分母凭空变小。
    """
    if byte_col <= 0:
        return 0
    return len(line.encode("utf-8")[:byte_col].decode("utf-8", "replace"))


def _line_mutation(lines, node, old, new, after=None, before=None):
    """在单行范围内把**操作符本身**换成 new，返回 (行下标, 字符列, 新整行) 或 None。

    `after` 给定时从该子表达式**末尾**开始找（布尔连接词/比较符都在左操作数之后），
    `before` 给定时到该子表达式**开头**为止（链式表达式里定位第 i 个运算符）。
    并且只按**词边界**匹配字母操作符 —— 修掉一类假变异：旧实现取 `old` 在节点
    范围内的首次文本出现，于是 `normalize_filename` 里的 `or`、`works` 里的 `or` 被替换成
    `and`，标识符被改成 `nandmalize_filename` / `wandks`，变异体靠 AttributeError 被
    "杀死"，分数虚高（inbox_import 17 个点里 6 个是这么来的）。
    """
    i, want = node.lineno - 1, old.strip()
    if node.lineno != node.end_lineno or i >= len(lines) or not want:
        return None                              # 跨行表达式 / 空操作符：跳过
    line = lines[i]
    anchor = after if after is not None else node
    if anchor.lineno != node.lineno:
        return None
    start = _char_col(line, anchor.end_col_offset if after is not None else node.col_offset)
    end = node.end_col_offset
    if before is not None:
        if before.lineno != node.lineno:
            return None
        end = before.col_offset
    seg = line[start:_char_col(line, end)]
    if want.isalpha():                           # and / or / not / True / False 走词边界
        found = re.search(r"(?<![0-9A-Za-z_])%s(?![0-9A-Za-z_])" % want, seg)
    else:                                        # 比较符号不会嵌在标识符里
        found = re.search(re.escape(want), seg)
    if not found:
        return None
    s, e = start + found.start(), start + found.end()
    if new == "" and line[e:e + 1] == " ":       # 去掉 not：连它后面那个空格一起删
        e += 1
    mutated = line[:s] + new + line[e:]
    return None if mutated == line else (i, s, mutated)


def _point(got, desc):
    return [(got[0], got[1], desc, got[2])] if got else []


def _mut_compare(node, lines):
    """比较运算符取反：`==`↔`!=`、`<`↔`>=`、`>`↔`<=`。链式比较逐个运算符。"""
    if not isinstance(node, ast.Compare):
        return []
    out = []
    for i, op in enumerate(node.ops):
        pair = OP_FLIP.get(type(op))
        if not pair:
            continue
        left = node.left if i == 0 else node.comparators[i - 1]
        got = _line_mutation(lines, node, pair[0], pair[1],
                             after=left, before=node.comparators[i])
        out += _point(got, "%s → %s" % pair)
    return out


def _mut_boolop(node, lines):
    """布尔连接词互换：`and`↔`or`。`a or b or c` 逐个运算符，不再只改第一个。"""
    if not isinstance(node, ast.BoolOp):
        return []
    old = "and" if isinstance(node.op, ast.And) else "or"
    new = "or" if old == "and" else "and"
    out = []
    for i in range(1, len(node.values)):
        got = _line_mutation(lines, node, old, new,
                             after=node.values[i - 1], before=node.values[i])
        out += _point(got, "%s → %s" % (old, new))
    return out


def _mut_not(node, lines):
    """去掉取反：`not x` → `x`。"""
    if not isinstance(node, ast.UnaryOp) or not isinstance(node.op, ast.Not):
        return []
    return _point(_line_mutation(lines, node, "not ", ""), "去掉 not")


def _mut_const(node, lines):
    """布尔常量翻转：`True`↔`False`。"""
    if not isinstance(node, ast.Constant) or not isinstance(node.value, bool):
        return []
    old, new = ("True", "False") if node.value else ("False", "True")
    return _point(_line_mutation(lines, node, old, new), "%s → %s" % (old, new))


# 四类变异互斥（一个节点只可能是其中一种），命中即跳出。
_MUTATORS = (_mut_compare, _mut_boolop, _mut_not, _mut_const)


def collect(src):
    """可变异点：[(行下标, 列, 说明, 变异后的整行)]，按源码顺序去重（）。"""
    tree = ast.parse(src)
    lines = src.splitlines(keepends=True)
    # 入口守卫不参与变异：`if __name__ == "__main__":` 改成 `!=` 后模块被 import 时就真的
    # 执行 main()（argparse 撞 pytest 的 argv 或直接开爬），测试进程当场死、整轮中止
    # （五个 cli 文件各栽一次）。按行文本认，项目里的守卫都是单行写法。
    guards = {i for i, ln in enumerate(lines) if "__name__" in ln and "__main__" in ln}
    out, seen = [], set()
    for node in ast.walk(tree):
        for fn in _MUTATORS:
            points = fn(node, lines)
            if not points:
                continue
            for p in points:
                key = (p[0], p[3])
                if p[0] in guards or key in seen:      # 入口守卫 / 同一行改出同样文本
                    continue
                seen.add(key)
                out.append(p)
            break
    out.sort(key=lambda p: (p[0], p[1]))
    return out


def _pyc_paths(path):
    """该模块可能被读到的字节码文件（含 PEP 3147 缓存与自定义缓存前缀）。"""
    import importlib.util
    base = os.path.basename(path)[:-3]
    return [importlib.util.cache_from_source(path)] + glob.glob(
        os.path.join(os.path.dirname(path), "__pycache__", base + ".*.pyc"))


def _drop_pyc(path):
    """丢掉该模块的字节码。

    必要性：pyc 的有效性只比对 `(mtime 秒, 源文件大小)`。`==`→`!=` 长度相同，若下一个
    变异体落在同一秒，解释器会**直接复用上一个变异体的字节码** —— 于是这个变异体的
    判定其实是上一个的。实测复现（磁盘上是 `a != b`，执行结果仍是 `a == b`）。
    """
    for p in _pyc_paths(path):
        try:
            os.remove(p)
        except OSError:                          # 不存在/被占用：没得读也就是安全的
            pass


def run_tests(tests, timeout):
    """跑指定测试：返回 (判定, 输出尾部, 退出码)。判定见 PYTEST_* 与 PYTEST_INFRA。"""
    cmd = [PY, "-m", "pytest", "-x", "-q", "--no-header", "-p", "no:cacheprovider"] + list(tests)
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "timeout", "", -1
    out = p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")
    rc = p.returncode
    if rc == 0:
        return "survived", out, rc
    if rc == PYTEST_KILLED:
        return "killed", out, rc
    if rc == PYTEST_IMPORT_KILLED:
        return "killed_import", out, rc
    # 退出码 3/4 也可能是**被测模块在 import 期就崩**（模块级 `CFG = load_config()`
    # 之类）——那不是环境坏了，是测试真的发现了错误（common.py 上实测，整轮曾被误中止）。
    if rc in PYTEST_INFRA and any(m in out for m in IMPORT_CRASH_MARKS):
        return "killed_import", out, rc
    raise InfraError("%s（pytest 退出码 %d）" % (PYTEST_INFRA.get(rc, "未知退出码"), rc))


def _tail(out, n=1):
    """末尾 n 行（不足时给全部）—— 中止信息里要贴证据，不能因为行数少就崩。"""
    lines = out.strip().splitlines()
    return " | ".join(lines[-n:])[:300] if lines else "(无输出)"


def baseline(module, tests, timeout):
    """空跑一次（探针见 `scripts/mutate_probe.py`）。不绿/没加载模块 → 抛 InfraError。"""
    tmp = tempfile.mkdtemp(prefix="mutprobe-")
    try:
        out_json = os.path.join(tmp, "r.json")
        cmd = [PY, PROBE, os.path.join(ROOT, module), out_json, "-x", "-q", "--no-header",
               "-p", "no:cacheprovider"] + list(tests)
        try:
            p = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise InfraError("基线跑超时（%d 秒），先把测试跑快到能被判定的程度" % timeout)
        text = p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")
        if not os.path.exists(out_json):
            raise InfraError("基线进程异常退出（退出码 %d），最后输出：%s"
                             % (p.returncode, _tail(text, 3)))
        with open(out_json, encoding="utf-8") as f:
            rep = json.load(f)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if rep["rc"] != 0:
        raise InfraError("测试集本身就是红的（退出码 %d）。变异分数只在「全绿基线」上才有意义，"
                         "否则每个变异体都会被记成「杀死」。最后输出：%s"
                         % (rep["rc"], _tail(text, 4)))
    if not rep["loaded"]:
        raise InfraError("这批测试没有加载 %s（跑完了但一次都没 import 到它）。"
                         "此时所有变异体都会「存活」，分数说的是「没跑」而不是「测试差」。"
                         "请补上直接 import 该模块的用例。" % module)
    passed = re.search(r"(\d+) passed", text)
    return {"pytest": rep["pytest"], "loaded": True, "passed": int(passed.group(1)) if passed else 0}


def apply_one(path, lines, idx, new_line):
    """把第 idx 行换成 new_line，返回原行（供还原）。"""
    original = lines[idx]
    lines[idx] = new_line
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("".join(lines))
    return original


def _write_back(path, lines):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("".join(lines))


def _run_one(path, lines, point, tests, timeout, idx, total, quiet):
    """施加一个变异体、跑测试、无条件还原，返回该条结果。"""
    lineno, col, desc, new_line = point
    _drop_pyc(path)
    orig_line = apply_one(path, lines, lineno, new_line)
    try:
        verdict, out, rc = run_tests(tests, timeout)
    finally:
        lines[lineno] = orig_line
        _write_back(path, lines)
        _drop_pyc(path)                          # 不让变异字节码留在仓库里
    if not quiet:
        print("  [%3d/%3d] 第 %-4d 行:%-3d %-18s → %s"
              % (idx, total, lineno + 1, col + 1, desc, verdict), flush=True)
    return {"line": lineno + 1, "col": col + 1, "what": desc, "verdict": verdict,
            "rc": rc, "head": _tail(out)}


def mutate(module, tests, limit=0, timeout=180, quiet=False):
    path = os.path.join(ROOT, module)
    if not os.path.isfile(path):
        raise InfraError("模块不存在：%s" % module)
    original_sha = _sha1(path)
    with open(path, encoding="utf-8", newline="") as f:
        src = f.read()
    points = collect(src)
    if limit:
        points = points[:limit]
    if not points:
        return {"module": module, "total": 0, "killed": 0, "survived": 0, "results": []}

    lines = src.splitlines(keepends=True)
    backup = path + BACKUP_EXT
    shutil.copy2(path, backup)
    t0 = time.time()
    results = []
    try:
        for n, point in enumerate(points, 1):
            results.append(_run_one(path, lines, point, tests, timeout, n, len(points), quiet))
    finally:
        _restore(path, backup, original_sha, lines, module)
    report = _summarize(module, results)
    report["seconds"] = round(time.time() - t0, 1)
    return report


def _restore(path, backup, original_sha, lines, module):
    """还原 + 校验 + 清字节码。备份丢了也要把内存里的原文写回去。"""
    if os.path.exists(backup):
        shutil.copy2(backup, path)
        os.remove(backup)
    else:                                        # 备份被外力删掉：用内存副本兜底
        _write_back(path, lines)
    _drop_pyc(path)
    if _sha1(path) != original_sha:
        raise SystemExit("致命：还原后 sha1 与原始不一致，请检查 %s" % module)


def _summarize(module, results):
    killed = [r for r in results if r["verdict"] in ("killed", "killed_import")]
    killed = [r for r in results if r["verdict"] in ("killed", "killed_import")]
    rest = [r for r in results if r["verdict"] not in ("killed", "killed_import")]
    return {"module": module, "total": len(results), "killed": len(killed),
            "killed_import": sum(1 for r in killed if r["verdict"] == "killed_import"),
            "survived": sum(1 for r in rest if r["verdict"] == "survived"),
            "timeout": sum(1 for r in rest if r["verdict"] == "timeout"), "results": results}


def render(rep, env=None):
    env = env or {}
    head = "=== 变异测试：%s ===" % rep["module"]
    if not rep["total"]:
        return head + "\n没有可变异点。"
    out = [head]
    if env:
        out.append("解释器 %s · pytest %s · 基线 %d 项通过 / %d 个测试文件（模块已加载）"
                   % (env.get("python", "?"), env.get("pytest", "?"), env.get("passed", 0),
                      env.get("files", 0)))
    denom = rep["killed"] + rep["survived"]
    score = "—" if not denom else "%.0f%%" % (100.0 * rep["killed"] / denom)
    out.append("变异体 %d 个，杀死 %d 个，存活 %d 个 → mutation score %s"
               % (rep["total"], rep["killed"], rep["survived"], score))
    if rep.get("killed_import"):
        out.append("  其中 %d 个是「收集期报错」杀死（变异把模块顶层改崩，测试根本没跑到）"
                   % rep["killed_import"])
    if rep.get("timeout"):
        out.append("  另有 %d 个超时，不计入分母（调大 --timeout 或先看是不是卡死）"
                   % rep["timeout"])
    for verdict, title in (("survived", "存活的变异体（这些地方改错了测试也不会红）"),
                           ("timeout", "超时的变异体（不计入分数）")):
        rows = [r for r in rep["results"] if r["verdict"] == verdict]
        if rows:
            out += ["", title + "："]
            out += ["    第 %-4d 行:%-3d  %s" % (r["line"], r["col"], r["what"]) for r in rows]
    return "\n".join(out)


def _validate(args):
    """开跑前的硬校验：文件、端口、解释器。任何一条不过都不该产出分数。"""
    missing = [t for t in args.tests if not os.path.exists(os.path.join(ROOT, t))]
    if missing:
        raise InfraError("测试文件不存在：%s（pytest 找不到文件会直接失败，"
                         "每个变异体都会被判成 killed → 假的 100%%）" % ", ".join(missing))
    try:
        p = subprocess.run([PY, "-m", "pytest", "--version"], capture_output=True)
    except OSError as e:
        raise InfraError("解释器起不来：%s（%s）" % (PY, e))
    if p.returncode != 0:
        raise InfraError("解释器 %s 里没有可用的 pytest（%s）。"
                         "请用装了 pytest 的解释器跑：python -m pytest --version 先验一遍。"
                         % (PY, _tail((p.stderr or p.stdout).decode("utf-8", "replace"))))
    if port_busy():
        raise InfraError("检测到 8766 端口有服务在跑——变异会改写源码，请先停掉面板再执行。")


def main(argv=None):
    ap = argparse.ArgumentParser(description="变异测试（会临时改写源码）")
    ap.add_argument("--module", required=True)
    ap.add_argument("--tests", nargs="+", default=[], help="跑哪些测试文件（--list 可省）")
    ap.add_argument("--limit", type=int, default=0, help="最多跑前几个变异体（按行号，0=全部）")
    ap.add_argument("--timeout", type=int, default=180, help="单个变异体的测试超时（秒）")
    ap.add_argument("--list", action="store_true", help="只列变异点，不改文件")
    ap.add_argument("--json", default="", help="把报告写成 JSON 到这个路径")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    if args.list:
        return _list_only(os.path.join(ROOT, args.module), args.module)

    lock = _Lock(note=args.module)
    holder = lock.acquire()
    if holder is not None:
        print("另一个变异任务正在跑（%s）。\n变异会改写源码，两个进程同时跑会互相还原对方的"
              "备份、把源码留在变异态，所以拒绝执行。" % holder, file=sys.stderr)
        return 2
    try:
        recover_leftovers()
        try:
            return _run(args)
        except InfraError as e:
            print("中止：%s" % e, file=sys.stderr)
            return 3
    finally:
        lock.release()


def _run(args):
    """正式跑一轮：校验 → 基线 → 变异。"""
    with open(os.path.join(ROOT, args.module), encoding="utf-8", newline="") as f:
        n_points = len(collect(f.read()))
    _validate(args)
    base = baseline(args.module, args.tests, args.timeout)
    print("%s 共 %d 个变异点，基线 %d 项通过（%d 个测试文件），开始变异…"
          % (args.module, n_points, base["passed"], len(args.tests)), flush=True)
    rep = mutate(args.module, args.tests, args.limit, args.timeout, args.quiet)
    env = {"python": "%s %s" % (os.path.basename(PY), sys.version.split()[0]),
           "pytest": base["pytest"], "passed": base["passed"], "files": len(args.tests)}
    print(render(rep, env))
    if args.json:
        rep["env"] = env
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
    return 0


def _list_only(path, module):
    """只列变异点。锁被别人占着时不去碰残留备份（那是对方正在用的现场）。"""
    if not os.path.isfile(path):
        print("模块不存在：%s" % module, file=sys.stderr)
        return 2
    lock = _Lock()
    if lock.acquire() is None:                   # 锁空着：顺手还原上次的残留
        try:
            recover_leftovers()
        finally:
            lock.release()
    else:
        print("（另一个变异任务正在跑，跳过残留备份的自动还原）", file=sys.stderr)
    with open(path, encoding="utf-8", newline="") as f:
        points = collect(f.read())
    print("%s 有 %d 个可变异点：" % (module, len(points)))
    for lineno, col, desc, _ in points:
        print("    第 %-4d 行:%-3d  %s" % (lineno + 1, col + 1, desc))
    return 0


if __name__ == "__main__":
    sys.exit(main())
