# -*- coding: utf-8 -*-
"""导入流水线的**在役**判据。

来由：`inbox_import.py` 变异基线只有 16.3%（43 点杀 7）。按函数归因后发现，26 个存活点里
**19 个落在死代码上**——把导入改成"一律进收件箱"后，`_import_archive` /
`_import_single` / `_import_group` / `_import_resolve_folder` / `_import_sort` /
`_import_status` / `_safe_subpaths` / `_find_batch_dup` 已经 0 调用点，却还留着 154 行。
本版把这 8 个函数整体删除（见该模块 docstring），此处只保留**仍在生产路径上**的两处判据：

- `_import_sniff_ext` —— 被 `_import_process` 调用（无扩展名的包进收件箱后要认得出来）
- `_other_info_of` —— 被 `routes/library.py` 调用（逐字段编辑器的"其他信息"栏）
"""
import io
import os

from werkzeug.datastructures import FileStorage

from services import inbox_import as imp


def _fs(name, data=b""):
    return FileStorage(io.BytesIO(data), filename=name)


def _lib_root(tmp_path, monkeypatch):
    """把文库根指到临时目录并清掉内存索引（同下面两个导入用例的既有做法）。"""
    import app

    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setitem(app.CFG, "root", str(root))
    app.state.index = {"v": 3, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None
    return app


# ---------------- _import_sniff_ext：无扩展名靠魔数 ----------------

def test_sniff_ext_fills_missing_extension_by_magic():
    """爬虫下载常不带扩展名，嗅探不出就会被当"不支持"跳过、收件箱里也认不出类型。"""
    name, ext = imp._import_sniff_ext(_fs("无名", b"PK\x03\x04rest"), "无名")
    assert ext == ".zip" and name == "无名.zip"


def test_sniff_ext_keeps_known_extension():
    name, ext = imp._import_sniff_ext(_fs("b.jpg", b"\xff\xd8\xff"), "b.jpg")
    assert (name, ext) == ("b.jpg", ".jpg")


def test_sniff_ext_unknown_stays_unknown():
    name, ext = imp._import_sniff_ext(_fs("d.txt", b"hello"), "d.txt")
    assert (name, ext) == ("d.txt", ".txt")


def test_sniff_ext_restores_stream_position():
    """嗅探要读文件头，读完必须把流复位，否则后面的 save 只能落半截内容。"""
    fs = _fs("无名", b"PK\x03\x04" + b"x" * 40)
    imp._import_sniff_ext(fs, "无名")
    assert fs.stream.tell() == 0, "流没有复位，后续 f.save() 会从偏移处开始写"


# ---------------- _other_info_of：逐字段编辑器的"其他信息"栏 ----------------

def test_other_info_of_keeps_all_loose_parts_in_order():
    """顺序是 语言标记 → 其他方括号 → 待定词条 → 其他圆括号（贴合文件名里的层次）。

    前这一栏只有 bare，其余括号段在逐字段模式里**凭空消失**（看不见也改不了）。
    """
    a = {"cn_lang": ["[中国翻訳]"], "other_brackets": ["[限定版]"],
         "bare": "画师甲", "other_parens": ["(特典)"]}
    assert imp._other_info_of(a) == "[中国翻訳] [限定版] 画师甲 (特典)"


def test_other_info_of_dedups_and_handles_empty():
    assert imp._other_info_of({"cn_lang": ["X", "X"]}) == "X"
    assert imp._other_info_of({}) == ""
    assert imp._other_info_of({"bare": ""}) == ""


# ---------------- _import_process：导入回执 ----------------

def test_import_process_reports_ok_true(tmp_path, monkeypatch):
    """回执的 `ok` 必须是 True —— 前端 `import.js` 按它判断整批是否成功。

    `{"ok": True}` 里的常量翻成 False，界面会报"导入失败"而文件其实都在收件箱里，
    用户会重复上传（于是收件箱堆出 `(2)` `(3)` 的副本）。
    """
    import app

    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setitem(app.CFG, "root", str(root))
    app.state.index = {"v": 3, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None

    fs = _fs("x.zip", b"PK\x03\x04payload")
    with app.app.app_context():
        body = app._import_process([(fs, "x.zip", "")]).get_json()

    assert body["ok"] is True, body
    assert body["imported"] == 1, body
    assert body["results"][0]["status"].startswith("已导入"), body["results"][0]


def test_import_process_sanitizes_illegal_filename(tmp_path, monkeypatch):
    """文件名里的 Windows 非法字符必须被清掉再落盘（否则 `f.save` 直接抛 OSError）。"""
    import app

    root = tmp_path / "lib"
    root.mkdir()
    monkeypatch.setitem(app.CFG, "root", str(root))
    app.state.index = {"v": 3, "originals_hash": "", "works": {}}
    app.state.index_keys.clear()
    app.state.lib["data"] = None

    fs = _fs("a?b.zip", b"PK\x03\x04payload")
    with app.app.app_context():
        body = app._import_process([(fs, "a?b.zip", "")]).get_json()

    assert body["imported"] == 1, body
    assert "?" not in body["results"][0]["status"]
    from pathlib import Path
    got = [p.name for p in Path(app._inbox_dir()).iterdir() if p.is_file()]
    assert got and all("?" not in n for n in got), got


# ---------------- _import_resolve_and_name：三个分支都必须给得出落盘名 ----------------

def _resolve(name, embed=False):
    """按 `_import_process` 的调用形态切 base/ext 后解析。"""
    import app

    base, ext = os.path.splitext(name)
    with app.app.app_context():
        return imp._import_resolve_and_name(base, ext, embed)


def test_resolve_known_circle_returns_both_names():
    """`[社团 (画师)]`：社团明确，落盘名走 new_name，逐字段编辑要 new_base。

    两者任一为空都会静默落成空文件名（`_sanitize_note` 之后 `f.save` 落到目录本身）。
    """
    circle, note = _resolve("[社团A (画师X)] 作品名.zip")
    assert circle == "社团A", circle
    assert note["new_name"] == "[社团A (画师X)] 作品名.zip", note
    assert note["new_base"] == "[社团A (画师X)] 作品名", note


def test_resolve_bare_term_opens_new_circle():
    """裸 `[待定词条]`：以词条本身新建档（不再进未分类），且 embed 两态各自的落盘名都要有。"""
    circle, note = _resolve("[待定词条] 标题.zip")
    assert circle == "待定词条", circle
    assert note["action"] == "new-archive" and note["term"] == "待定词条", note
    assert note["new_base"] == "[待定词条] 标题", note

    circle2, note2 = _resolve("[待定词条] 标题.zip", embed=True)
    assert circle2 == "待定词条", circle2
    assert note2["new_name"] == "[待定词条] 标题.zip", note2
    assert "new_base" not in note2, note2


def test_resolve_untagged_file_still_gets_a_name():
    """没有社团也没有待定词条（只有语言标记/纯标题）→ 归"未分类"，但必须有可用落盘名。

    这条分支的 `or base + ext` 一旦失效，收件箱里就会出现名字为空的行。
    """
    circle, note = _resolve("[中国翻訳] 标题.zip")
    assert circle == "", circle
    assert note["new_name"] == "标题 [中国翻訳].zip", note
    assert note["new_base"] == "标题 [中国翻訳]", note

    circle2, note2 = _resolve("无标签标题.zip")
    assert circle2 == "", circle2
    assert note2["new_name"] == "无标签标题.zip" and note2["new_base"] == "无标签标题", note2


# ---------------- _import_process：回执里的文件名是前端唯一线索 ----------------

def test_import_receipt_keeps_file_name(tmp_path, monkeypatch):
    """回执的 `file` / `rel` 为空 → 导入结果列表出现一行空名字，用户不知道哪个文件成了。"""
    app = _lib_root(tmp_path, monkeypatch)

    fs = _fs("x.zip", b"PK\x03\x04payload")
    with app.app.app_context():
        body = app._import_process([(fs, "x.zip", "")]).get_json()

    assert body["results"][0]["file"] == "x.zip", body["results"][0]
    assert body["results"][0]["rel"] == "x.zip", body["results"][0]


def test_import_failure_receipt_keeps_file_name(tmp_path, monkeypatch):
    """落盘失败那条回执同样要带文件名与 rel —— 用户得靠它去重试，而不是重传整批。"""

    class _Boom:
        filename = "boom.zip"
        stream = io.BytesIO(b"")

        def save(self, dst):
            raise OSError("磁盘已满")

    app = _lib_root(tmp_path, monkeypatch)
    with app.app.app_context():
        body = app._import_process([(_Boom(), "子目录/boom.zip", "")]).get_json()

    row = body["results"][0]
    assert body["imported"] == 0 and row["status"] == "失败", body
    assert row["file"] == "boom.zip", row
    assert row["rel"] == "子目录/boom.zip", row
    assert "磁盘已满" in row["message"], row
