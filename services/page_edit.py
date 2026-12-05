# -*- coding: utf-8 -*-
"""services/page_edit.py —— 压缩包内的页面级编辑（3.9.31）。

来由：以前只有「删除首页图片」一件事，zip 重写直接写在 `routes/manage.py` 里。现在要支持
"平铺页里勾任意几页一起删"（用户 2026-11-16 需求），同一套重写被两处需要，抽成底座：

  * `rewrite_without(path, entries)`：**一次**重写同时移除多条。逐条重写会把整包反复
    解压——80 页 40MB 的包删 10 页就是 400MB 读写，还要落 10 次临时文件；
  * 同目录临时文件 + `os.replace` 原子替换：任何一步失败，原包保持完好；
  * 动笔前撒手本进程已打开的压缩包句柄（Windows 上被占用时 `os.replace` 直接 WinError 32）。

**不备份**：用户 2026-11-16 明确要求"不备份，直接物理删除"。这一步就真的不可恢复——
调用方（`routes/pages.py`）必须在界面上给出确认，别在服务端偷偷留后路。
"""
import os
import tempfile
import zipfile


def _zip_info(i):
    """复制一个 ZipInfo 的属性（时间/压缩方式/属性/注释），重写后条目不丢元数据。"""
    zi = zipfile.ZipInfo(i.filename, date_time=i.date_time)
    zi.compress_type = i.compress_type
    zi.external_attr = i.external_attr
    zi.internal_attr = i.internal_attr
    zi.create_system = i.create_system
    zi.comment = i.comment
    return zi


def rewrite_without(path, entries):
    """把 `entries`（包内页名）从压缩包里物理移除。返回 `(错误文案, HTTP 状态)`。

    成功返回 `("", 0)`。不存在的条目**跳过**（连点两次删除不该报错），但一条都没删掉时
    如实说明——否则界面会以为成功、页数却一点没变。
    """
    import app
    want = {str(e) for e in (entries or []) if str(e)}
    if not want:
        return "没有指定要删除的页面", 400
    abspath = os.path.abspath(path)
    with app._archive_lock:                 # 先弃用本进程已打开的压缩包句柄
        for k in [k for k in app._archive_handles if k.lower() == abspath.lower()]:
            app._archive_handles.pop(k, None)
    try:
        fd, tmp = tempfile.mkstemp(prefix="page_del_", suffix=".zip.tmp",
                                   dir=os.path.dirname(abspath))
        os.close(fd)
        try:
            removed = _copy_without(path, tmp, want)
            if not removed[0]:
                return removed[1], 400
            # 读句柄已关闭，同目录 os.replace 原子替换；失败时原包完好
            os.replace(tmp, path)
            tmp = None
        finally:
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
    except PermissionError:
        return "压缩包被占用（阅读器/其他程序正打开它），请关闭后重试", 500
    except (OSError, zipfile.BadZipFile) as e:
        return "压缩包重写失败：" + str(e), 500
    return "", 0


def _copy_without(path, tmp, want):
    """把 path 里不在 want 的条目拷进 tmp。返回 `(是否至少删掉 1 条, 说明)`。"""
    removed = 0
    with zipfile.ZipFile(path, "r") as zin, zipfile.ZipFile(tmp, "w") as zout:
        for i in zin.infolist():
            if i.filename in want:
                removed += 1
                continue
            zout.writestr(_zip_info(i), zin.read(i.filename))
        if zin.comment:
            zout.comment = zin.comment
    if not removed:
        return False, "要删除的页面在压缩包里不存在（请重新扫描后重试）"
    return True, ""
