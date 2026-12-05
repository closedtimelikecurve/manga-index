# -*- coding: utf-8 -*-
"""services/manage.py —— 删除 / 改名 / 合并归档（Stage7 从 app.py 抽出）。

为什么连组内互调也写 `app.xxx`：测试大量 `monkeypatch.setattr(app, "_delete", ...)`
（`test_delete_api` / `test_features_v23`）；组内直呼模块函数会绕过桩、真删文件。
（前写作 `h().xxx`，语义完全一样：每次从 app 模块取属性。）
"""
import hashlib
import os
import shutil
import sys
import time

import djc_parse as _dp
import meta_store as meta

from services import delete_audit as _delete_audit

def _delete(path):
    """直接删除文件/目录（不再经由系统回收站，不可还原）。
    被占用（WinError 32/33 级瞬态冲突）时先排空在读线程再重试 3 次。

    **每次删除都留账**（`services/delete_audit`，JSON Lines 落 `_logs/delete_audit.log`）。
    2026-10-30 四部 777~1036 页的作品被静默删除，日志里一个字都没有，事后只能靠
    meta 快照与历史索引倒推。记账放在 `_delete` 里而不是各调用点：删作品、删社团目录、
    清重复项、收件箱删源全都经它，一处覆盖全部入口。审计失败只 warn，不影响删除结果。
    """
    import app
    info = _delete_audit.facts(path)          # 删前取证据：删完 size 就没了
    for i in range(3):
        app._archive_quiesce([path])   # 关缓存句柄 + 等在读线程排空（比单次 forget 更彻底）
        if app._delete_once(path):
            _delete_audit.record(path, info, True)
            return True
        if i < 2:
            time.sleep(0.4 * (i + 1))
    _delete_audit.record(path, info, False)
    return False

def _delete_once(path):
    """执行一次直接删除（文件 os.unlink，目录 shutil.rmtree）。"""
    try:
        if os.path.isdir(path):
            shutil.rmtree(path)
        else:
            os.unlink(path)
        return True
    except Exception:
        return False

def _invalidate_after_delete(path):
    """删除后失效与该路径相关的各层缓存（索引/压缩包句柄/页面与封面缓存随重扫重建）。"""
    import app
    p = os.path.abspath(path)
    with app._archive_lock:
        for k in [k for k in app._archive_handles if k.lower() == p.lower()]:
            app._archive_handles.pop(k, None)
    app._lib_touch()        # 下次请求触发重扫（增量索引下很快）

def _path_in_root(path):
    """路径必须位于文库根内且不等于根本身。"""
    import app
    root_real = os.path.realpath(app.CFG.get("root", ""))
    p_real = os.path.realpath(str(path))
    return p_real.lower().startswith(root_real.lower() + os.sep)

def _path_same_or_under(path, dir_path):
    """path 是否等于 dir_path 或位于其内部（真路径比较，大小写不敏感）。"""
    d = os.path.realpath(str(dir_path)).lower().rstrip("\\/")
    p = os.path.realpath(str(path)).lower().rstrip("\\/")
    return p == d or p.startswith(d + os.sep)

def _purge_circle_dir(dir_path):
    """解散社团后清除原目录：整棵目录树直接删除（不可还原），
    不留空文件夹；目录内未搬走的残留文件（非作品）一并直接删除。
    返回 True 表示原目录已不存在（已清除或本来就没有）。"""
    import app
    try:
        if not os.path.isdir(dir_path):
            return True
        app._archive_forget_tree(dir_path)
        return bool(app._delete(dir_path))
    except Exception:
        return False

def _split_work_name(w):
    """作品名拆成 (主干, 扩展名)。3.7.124 起只剩压缩包，恒有扩展名。"""
    return os.path.splitext(os.path.basename(w["path"]))

def _work_group_name(w):
    """作品当前所属社团名（取自最近一次扫描缓存；找不到返回 ""）。
    3.0 元数据 key 迁移的基准：改名/归档落位后据此把 DB 里的 key 一并迁移。

    **路径必须走 `_same_path`**：原来写的是 `os.path.abspath(x) == p`，纯字符串
    比较——Windows 上 `Someartist` 与 `SomeArtist` 是同一个目录、字符串却不等，于是找不到
    归属、key 不迁移，阅读进度/评分/收藏静默错位。`_same_path` 的 docstring 早写明了这一点，
    这里是同一个坑的第二处（变异测试挖出来的）。
    """
    import app
    try:
        p = str(w.get("path") or "")
        for g in app.get_library()["groups"]:
            for x in g["works"]:
                if app._same_path(x.get("path"), p):
                    return g["name"]
    except Exception:
        app.log.exception("解析作品归属社团失败")
    return ""

def _resolve_archive_term(parsed, full_name, current):
    """判定「这部作品该归入哪个档案夹」——`_apply_rename` 的决策核心（拆出）。

    原先这段判断连同改名/移动/落库混在同一个 120 行函数里（圈复杂度 46），
    但它其实是**独立的一条业务规则**：文件名解析结果 → 档案目录词条。

    返回 (parsed, term, dissolved_hit)：
      * term 非空 = 归档到该词条的档案夹；
      * term 为空 = **不归档**：只规范化文件名、不移动（作品留在原目录；原本在收件箱的仍在
        收件箱）。"不擅自移走"是刻意的——黑名单/已解散词条降级时，把文件踢到别处比留在
        原地更让人困惑（见 `test_apply_rename_blocked_by_blacklist`）；
      * dissolved_hit = 命中的已解散社团名（仅用于给用户一句准确的提示）。
    优先级（顺序即语义，改动前先看 MEMORY「寻址」章）：
      ① 文件名的社团名；
      ② 主词条不可用（无/黑名单/已解散）时做**词条救援**：从后续括号里找词条库已收录的
         个人名，命中则按该个人名归档；
      ③ 裸 [词条] → 以词条本身建个人档（2026-09-25 起不再反查社团名）；
      ④ 黑名单/已解散 → 降级，作品留在收件箱（文件名里的括号原样保留）。

    结构：学习 / 救援 / 降级各成函数（cc 20→5）。
    """
    import app
    _learn_personals(parsed)
    term = parsed["circle"] or ""
    if _needs_rescue(term, parsed):
        parsed = _rescue_bare_term(parsed, full_name, current)
    if not term and parsed["bare"]:
        # 裸 [词条] 作品：按词条本身建个人目录（2026-09-25 作废"自动补社团名"——
        # 不再反查词条库把待定词条改写为 [社团 (个人)] 并归入该社团）。
        # 陌生词条照常学习（个人名→个人目录），供增补信息预填与后续归档参考。
        term = parsed["bare"]
        app._known_learn(parsed["bare"], parsed["bare"])
    if not term:
        term = parsed["bare"] or ""
    term, dissolved_hit = _degrade_term(term)
    return parsed, term, dissolved_hit


def _learn_personals(parsed):
    """合作作品逐位学习（每人都进词条库）。"""
    import app
    for a in (parsed.get("personals") or ([parsed["personal"]] if parsed["personal"] else [])):
        app._known_learn(parsed["circle"], a)


def _needs_rescue(term, parsed):
    """主词条不可用（无 / 黑名单 / 已解散）时才做词条救援。"""
    import app
    if term:
        return False
    bare = parsed["bare"]
    return not bare or app._term_blacklisted(bare) or bare in app._dissolved_circles()


def _rescue_bare_term(parsed, full_name, current):
    """从后续括号里找词条库已收录的个人名，命中则按该个人名归档。
    例：…【無邪気漢化組】 [玉砂糖] → 銀糖製菓 (玉砂糖)。"""
    import app
    rescued = app._rescue_personal(full_name if full_name != current else current)
    if rescued and rescued != parsed["bare"]:
        return dict(parsed, bare=rescued, personals=[rescued])
    return parsed


def _degrade_term(term):
    """黑名单 / 已解散词条降级 → (term, dissolved_hit)；降级后 term 为空（作品留在收件箱）。"""
    import app
    if term and app._term_blacklisted(term):
        # 词条黑名单（含"重嵌"/"Digital"等）：不作为社团名，作品留未分类
        return "", ""
    if term and term in app._dissolved_circles():
        # 已解散的社团：词条降级不再作社团，作品留在未分类；
        # 文件名里的括号与已有其他词条原样保留（不会互相顶替）
        return "", term
    return term, ""

def _archive_dest_of(term, new_full_name):
    """归档目标目录（含画师子目录）；term 为空返回 None。
    （3.7.125 从 `_apply_rename` 拆出，控制函数行数；判定口径不变。）"""
    import app
    if not term:
        return None
    dest_name = app._existing_archive_dir(app._archive_dir_name(term))
    dest_dir = os.path.abspath(os.path.join(app.CFG.get("root", ""), dest_name))
    # 社团内多画师合作再多套一层画师子目录（`[A (b,c)]` → `A\b,c\`），
    # 与入库那条路共用 `services/coop._archive_subdir` 的同一判定。
    sub = app._archive_subdir(term, new_full_name)
    if sub:
        dest_dir = os.path.join(dest_dir, app._existing_archive_dir(sub, dest_dir))
    return dest_dir


def _rename_unchanged_msg(dissolved_hit, archive):
    """名字没变且不会搬移时的回话（archive=False = 收件箱语境，改名也不搬）。
    （3.7.125 从 `_apply_rename` 拆出，控制函数行数。）"""
    if not archive:
        return "文件名无需修改（仍在收件箱）"
    if dissolved_hit:
        return f"社团「{dissolved_hit}」已解散，词条降级，作品留在原处"
    return "文件名无需修改"


def _apply_rename(w, new_full_name, group_hint="", archive=True):
    """重命名作品文件/文件夹，并按解析出的社团（或待定词条）自动建档归档。
    无词条（无社团也无待定词条）的作品保留原位（未分类）。
    group_hint：调用方已知的作品当前社团名（批量调用传入可避免逐部回扫定位）。
    archive=False：**只规范化改名、不归档**——收件箱「增补信息」专用（2026-11-07
    用户裁决：补信息与归档分离），改完留在收件箱，归档交给收件箱「确认入库」。

    结构：改名 `_rename_in_place`、归档 `_archive_into`、DB key 迁移 `_meta_moved`、
    目标目录 `_archive_dest_of`。**顺序即语义**：先原地改名，再搬档案夹，key 跟着最终落点走。
    """
    import app
    app._archive_quiesce([w.get("path", "")])   # 关缓存句柄 + 等在读线程排空（WinError 32 防御）
    old_group = group_hint or app._work_group_name(w)
    try:
        app.meta.snapshot("改名/归档前")         # 备份时间机器：结构变更前快照（60s 节流）
    except Exception:
        app.log.exception("批量改名：快照失败，本次操作没有回滚点")

    new_full_name = _sanitize_full_name(new_full_name)
    parent = os.path.dirname(w["path"])
    current = os.path.basename(w["path"])
    parsed = app.parse_filename(new_full_name if new_full_name != current else current,
                                app.state.originals, app.state.norm_to_canon)
    parsed, term, dissolved_hit = app._resolve_archive_term(parsed, new_full_name, current)
    dest_dir = _archive_dest_of(term, new_full_name) if archive else None

    if new_full_name == current and (not archive or not term
                                     or _same_path(dest_dir, parent)):
        # 名字没变且不会搬移：按语境区分"无事发生"。
        # 注意 archive+term 但位置不对时**不能早退**——原名不变也要搬到档案夹（改名≠搬移）。
        if archive and term:
            return True, "文件名无需修改（已在对应档案夹内）"
        return True, _rename_unchanged_msg(dissolved_hit, archive)

    dst, err = _rename_in_place(w["path"], new_full_name, current, parent)
    if err:
        return False, err
    filed = ""
    if archive:
        filed, early = _archive_into(dst, dest_dir, parent, old_group, w["name"])
        if early is not None:
            return early
    app._lib_touch()
    return True, _rename_outcome(term, filed, dissolved_hit, parent, archive)


def _rename_outcome(term, filed, dissolved_hit, parent, archive=True):
    """改名结束后该回什么话（从 `_apply_rename` 尾部抽出：三种位置的判断把那个
    函数顶到 57 行 / cc 17）。

    **没识别出社团时文件并没有被移动**，所以提示必须写出它究竟留在哪：
    从前这里一律说"保留在收件箱"，而实现只做原地改名——用户按提示去收件箱翻，
    自然什么都没有（2026-10-30 报障）。"不擅自移走"是刻意的（黑名单/已解散降级时
    把文件踢到别处比留在原地更让人困惑），错的只是这句话。
    """
    import app
    if not archive:
        # 收件箱增补信息（补信息与归档分离）：只规范化，归档交给「确认入库」
        return f"已规范化（仍在收件箱）——归档请用「确认入库」"
    if filed:
        return f"已规范化并归档到社团「{filed}」"
    if term:
        return f"已规范化（作品位于社团「{term}」内）"
    if _same_path(parent, app._inbox_dir()):
        tail = "仍在收件箱"
    elif _same_path(parent, app.CFG.get("root", "")):
        tail = "留在文库根目录（散包区），未移动"
    else:
        tail = f"留在原目录「{os.path.basename(parent)}」，未移动"
    if dissolved_hit:
        return f"已规范化（社团「{dissolved_hit}」已解散，{tail}）"
    return f"已规范化（未识别出社团，{tail}）"


def _sanitize_full_name(new_full_name):
    """Windows 非法字符兜底清洗（保留扩展名）。"""
    import app
    base, ext = os.path.splitext(new_full_name)
    safe = app._dp.sanitize_windows_name(base)
    return (safe + ext) if safe else new_full_name


def _rename_in_place(path, new_full_name, current, parent):
    """原名没变就不动；否则在**同目录**内改成新名。返回 (dst, 错误文案)。"""
    import app
    if new_full_name == current:
        return path, ""
    try:
        dst = app.unique_path(os.path.join(parent, new_full_name))
        ok, err = app._rename_with_retry(path, dst)
        if not ok:
            return None, "重命名失败：" + err
        return dst, ""
    except Exception as e:
        return None, "重命名失败：" + str(e)


def _archive_into(dst, dest_dir, parent, old_group, wname):
    """把已改好名的作品搬进目标档案夹。返回 (filed, 提前返回的结果|None)。

    重复守卫：目标里已有**同名同大小且内容一致**的作品（部分成功/重复下载所致）→
    直接删掉手上这份，**绝不造 "(2)" 第二份**。提示里说清在**哪个目录**清的——从前
    一律写"收件箱"，目标是社团目录时也是这句话，用户会去收件箱找一个根本没进过收件箱的文件。

    **判重前必须确认是两份不同文件**（`_same_size_file`）+ 内容真的相同（`_same_content`）：
    2026-10-30 因为目录名大小写差异，`pre` 指向了 `dst` 自己，"同名同大小"成立，
    四部 777~1036 页的作品被当重复删掉。凡是拿不准的一律**不删**，另存一份。
    """
    import app
    if not dest_dir or _same_path(dest_dir, parent):
        _meta_moved(old_group, wname, dst)      # 仅改名未挪目录（或目标即当前目录）
        return "", None
    try:
        os.makedirs(dest_dir, exist_ok=True)
        pre = os.path.join(dest_dir, os.path.basename(dst))
        dup = _same_size_file(pre, dst)
        if dup and _same_content(pre, dst):
            app._archive_quiesce([dst])
            if app._delete(dst):
                app._lib_touch()
                where = ("收件箱" if _same_path(dest_dir, app._inbox_dir())
                         else f"社团「{_filed_name(dest_dir)}」")
                return "", (True, f"已存在相同作品，已清理重复项（{where}）")
        elif dup:
            # 同名同大小、内容却不同：不是重复。照常另存，谁都不删。
            app.log.warning("判重跳过：%s 与 %s 同名同大小但内容不同，另存不删", pre, dst)
        final = app.unique_path(pre)
        ok, err = app._rename_with_retry(dst, final)
        if not ok:
            _meta_moved(old_group, wname, dst)  # 原地改名成功、归档移动失败：key 仍要跟着走
            app._lib_touch()
            return "", (True, f"已规范化，但归档移动失败：{err}")
        _meta_moved(old_group, wname, final)
        return _filed_name(dest_dir), None
    except Exception as e:
        _meta_moved(old_group, wname, dst)
        app._lib_touch()
        return "", (True, f"已规范化，但归档移动失败：{e}")


def _filed_name(dest_dir):
    """提示里该怎么称呼目标目录。

    落位可能是 `A\\b,c\\`（社团内多画师合作），只报 basename 会变成
    「已归档到社团「b,c」」——社团名被画师子目录顶掉。故报**相对文库根**的路径。
    """
    import app
    try:
        rel = os.path.relpath(dest_dir, app.CFG.get("root", ""))
    except ValueError:
        return os.path.basename(dest_dir)
    return rel.replace(os.sep, "\\") if rel and not rel.startswith("..") else os.path.basename(dest_dir)


def _same_path(a, b):
    """两个路径是否指向**同一个文件/目录**。

    **不能用 `os.path.abspath(a) == os.path.abspath(b)`**：那只是字符串比较，而 Windows
    上 `D:\\<文库根>\\Someartist` 与 `D:\\<文库根>\\SomeArtist` 是**同一个目录**、字符串却不等。
    `os.path.samefile` 走文件系统（顺带识破 8.3 短名与软链），路径还没建出来时退回
    normcase 比较。2026-10-30 的删档事故就是字符串比较造成的，别改回去。
    """
    if not a or not b:
        return False
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _same_size_file(pre, dst):
    """目标里已有同名同大小的**另一个**非空文件（判重复用）。

    **同一个文件不算重复**（`_same_path` 先拦住）。2026-10-30 事故链：
    改名 `[AIGenerated] Someartist1.zip` 后探出的归档目录是 `Someartist`（f 小写），
    真实目录是 `SomeArtist`——字符串比较判成"另一个目录"，`_archive_into` 于是把
    `pre` 拼成 dst 自己，同名同大小当然成立 → 刚改好名的作品被当重复**删掉**
    （4 部 777~1036 页）。判重只能"确认是两份不同文件"才成立。
    """
    import app
    if not os.path.exists(pre) or _same_path(pre, dst):
        return False
    size = app._path_size(dst)
    return size > 0 and app._path_size(pre) == size


def _same_content(a, b):
    """两个文件内容是否**逐字节一致**（判重的第二道闸）。

    判重以前只看"同名 + 大小相同"，够快但会误杀：同社同标题的两份不同内容、
    或者残缺下载恰好凑成同样字节数，都会被当成重复直接删掉，而 `_delete` 不进回收站。
    大小相同已经很难得，这里再把内容比一遍——几百分之一秒的读盘，换"绝不删错"。
    算不出来（被占用 / 读取失败）一律当作**不同**：宁可留一份多余的。
    """
    def digest(p):
        hh = hashlib.sha1()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                hh.update(chunk)
        return hh.hexdigest()

    try:
        return digest(a) == digest(b)
    except OSError:
        return False


def _meta_moved(old_group, wname, new_path):
    """3.0：落位成功后把元数据库里的 key（含阅读/评分/收藏关联）迁到新 key。
    根目录散包（虚拟社团）key 由解析决定，留给下轮扫描对账，这里跳过。"""
    import app
    try:
        if not old_group:
            return
        d = os.path.dirname(os.path.abspath(new_path))
        if d == os.path.abspath(app.CFG.get("root", "")):
            return
        ng = os.path.basename(d)
        if ng:
            app.meta.rename_work_key(old_group + "/" + wname,
                                     ng + "/" + os.path.splitext(os.path.basename(new_path))[0])
    except Exception:
        app.log.exception("迁移作品元数据失败（阅读进度/评分可能错位）")

def _merge_circle_into(g, gname, new_name, src, dst):
    """社团合并（HTTP 壳）：合并逻辑全在 `merge_circle_core`，这里只包成响应。

    与「解散」的区别：解散是把作品丢进「未分类」，合并是并入另一个已有社团（两社合一），
    作品本身的存储结构与文件名一概不动，只是换了一层父目录。
    """
    import app
    res = merge_circle_core(gname, new_name, src, dst, g["works"])
    if res.pop("fatal", False):
        return app.jsonify(res), 500
    return app.jsonify(res)


def merge_circle_core(gname, new_name, src, dst, works):
    """社团合并的**执行体**：把源社团作品逐部搬进目标社团（文件名不变、绝不覆盖），
    源目录搬空后整棵删除；元数据库的作品 key / 画师→社团映射随之迁到目标社团。

    从 `_merge_circle_into` 抽出：扫描前的自动归位（`reconcile.auto_reconcile`）
    跑在扫描线程里、没有 Flask 请求上下文，`jsonify` 用不了，所以执行体只返回 dict。
    `fatal=True` 表示"一部都没搬成"，HTTP 壳据此回 500。

    结构：搬作品 `_move_circle_works`、搬残留 `_move_circle_leftovers`、
    清源目录 `_merge_cleanup_dir`（cc 24→6）。
    """
    import app
    moved, failed = _move_circle_works(works, dst)
    if moved == 0 and failed:
        return {"ok": False, "fatal": True, "merged": True, "moved": 0,
                "failed": failed, "cleaned_dirs": 0,
                "message": "没有作品可合并（" + (failed[0][:80] if failed else "目录可能被占用") + "）"}
    for w in works:                           # 失效旧路径的句柄/页面缓存
        app._invalidate_after_delete(w["path"])
    # 非作品的残留条目（如同目录下的说明文件）也一并搬走，才好把空目录连根摘掉
    leftovers = _move_circle_leftovers(src, dst)
    dir_cleared, dir_note = _merge_cleanup_dir(src, failed)
    try:
        app.meta.merge_circles(gname, new_name)   # 元数据库：档案与映射迁到目标社团
    except Exception:
        app.log.exception("合并社团元数据失败")
    # 作品已搬进目标目录 → 旧社团名下的封面坐标失效，重定向到正名社团。
    # 目标社团自己设过封面时保留那份（"合并后的新区，其封面继承自正名社团"）。
    app._region_cover_migrate("circle", gname, new_name, retarget=True)
    app._lib_touch()
    cleaned = app._clean_empty_dirs()
    msg = f"已合并：「{gname}」→「{new_name}」（目标社团已存在，{moved} 部作品并入"
    if leftovers:
        msg += f"，另有 {leftovers} 个残留条目一并搬入"
    msg += "）"
    if dir_cleared:
        msg += "，源目录已清除"
    if failed:
        msg += f"，{len(failed)} 部移动失败"
    if cleaned:
        msg += f"，自动清理 {len(cleaned)} 个空文件夹"
    msg += dir_note
    return {"ok": not failed and not dir_note, "merged": True, "moved": moved,
            "failed": failed, "cleaned_dirs": len(cleaned), "message": msg}


def _move_circle_works(works, dst):
    """把源社团的作品逐个搬进目标社团（重名让位、绝不覆盖）。返回 (moved, failed)。"""
    import app
    moved, failed = 0, []
    for w in works:
        p = w["path"]
        if not app._path_in_root(p) or not os.path.exists(p):
            failed.append(os.path.basename(p) + "（文件不存在）")
            continue
        app._archive_quiesce([p])      # 关缓存句柄 + 等在读线程排空（WinError 32 防御）
        try:
            base = os.path.basename(p)        # 3.7.124：只剩压缩包，不用再给目录去尾分隔符
            dest = app.unique_path(os.path.join(dst, base))
            ok, err = app._move_with_retry(p, dest)
            if not ok:
                failed.append(os.path.basename(p) + "（" + err[:60] + "）")
                continue
            moved += 1
        except Exception as e:
            failed.append(os.path.basename(p) + "（" + str(e)[:60] + "）")
    return moved, failed


def _move_circle_leftovers(src, dst):
    """把源目录里非作品的残留条目也搬进目标社团，好让空目录能被连根删掉。"""
    import app
    leftovers = 0
    try:
        for nm in sorted(os.listdir(src)):
            sp = os.path.join(src, nm)
            if not app._path_in_root(sp):
                continue
            try:
                app._archive_quiesce([sp])
                app._move_with_retry(sp, app.unique_path(os.path.join(dst, nm)))
                leftovers += 1
            except Exception:
                app.log.exception("移动社团残留文件失败（源目录可能无法清除）")
    except OSError:
        pass
    return leftovers


def _merge_cleanup_dir(src, failed):
    """源目录处理：仍有作品没搬走就保留；否则整棵清除。返回 (是否已清除, 附注文案)。"""
    import app
    if not app._path_in_root(src):
        return False, "；源目录不在文库根内，已跳过清除"
    if failed:
        return False, "；源目录保留（仍有作品未搬出）"
    if not app._purge_circle_dir(src):
        return False, "；源目录清除失败（可能被占用），请手动删除"
    app._invalidate_after_delete(src)
    return True, ""

def _clean_empty_dirs():
    """清扫文库内空文件夹（无任何文件的目录链自底向上逐层删除）；
    返回删除的相对路径列表。供解散/删除社团后自动调用。"""
    import app
    root = os.path.abspath(app.CFG.get("root", ""))
    if not os.path.isdir(root):
        return []
    protect = {root, os.path.join(app.APP_DIR, "_inbox")}
    dirs_all = []
    for dirpath, dirnames, _f in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in app.IGNORE_DIRS and not d.startswith(".")]
        for d in dirnames:
            dirs_all.append(os.path.join(dirpath, d))
    dirs_all.sort(key=lambda x: x.count(os.sep), reverse=True)
    removed = []
    for x in dirs_all:
        ax = os.path.abspath(x)
        if ax in protect or os.path.islink(ax):
            continue
        try:
            if not os.listdir(ax):
                os.rmdir(ax)
                removed.append(ax)
        except OSError:
            pass
    return [os.path.relpath(x, root) for x in removed]
