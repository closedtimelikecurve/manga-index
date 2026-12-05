# -*- coding: utf-8 -*-
"""真实文库里的恶劣形态。

**为什么要有这个文件。** 2026-10-30 的删档事故只在 Windows 真机上发生——目录叫
`SomeArtist`、文件名里是 `Someartist`，只差一个字母的大小写，代码拿字符串比路径，
判成"另一个目录"，把作品当重复删掉了。而 67 个测试都用 `tmp_path` 造干净环境，
永远撞不上这种形态——813 个用例全是绿的。

形态库把这些「只有真机才有」的东西变成可参数化的夹具，让破坏性操作在恶劣形态下
也跑一遍。

**收录原则：能稳定创建的才收。** 需要在 `\\\\?\\` 前缀下才建得出来的形态（尾随空格 /
尾随点 / 8.3 短名 / 超长路径）先不收——它们要么得改测试基建，要么依赖机器配置，
贸然放进来只会让测试在别人机器上莫名其妙地红。`SKIPPED_SHAPES` 记着它们为什么不收，
等真要覆盖时再攻。
"""
import os
from dataclasses import dataclass

from pathlib import Path


@dataclass(frozen=True)
class Shape:
    """一种"真实但刁钻"的目录 / 文件名组合。

    key        —— 出现在 pytest 用例 id 里，简短、ASCII
    label      —— 中文说明，失败时一眼看出是哪种形态
    dir_name   —— 社团目录名
    file_name  —— 作品文件名
    renamed    —— 改名目标（保留同样的刁钻特征）
    """

    key: str
    label: str
    dir_name: str
    file_name: str
    renamed: str

    def build(self, root, payload=b"x" * 1024):
        """在 root 下建好这个形态，返回 (目录路径, 文件路径)。"""
        d = Path(str(root)) / self.dir_name
        d.mkdir(parents=True, exist_ok=True)
        f = d / self.file_name
        f.write_bytes(payload)
        return d, f

    def can_build(self, root):
        """本机能不能建出这个形态（主要是长度 / 非法字符差异）。"""
        try:
            d, f = self.build(root)
            ok = d.is_dir() and f.is_file()
            f.unlink()
            d.rmdir()
            return ok
        except OSError:
            return False


SHAPES = [
    Shape(
        key="case_conflict",
        label="目录名大写、文件名里小写（事故原形）",
        dir_name="SomeArtist",
        file_name="[Someartist] 1.zip",
        renamed="[Someartist] 2.zip",
    ),
    Shape(
        key="case_reverse",
        label="目录名小写、文件名里大写",
        dir_name="someartist",
        file_name="[SomeArtist] 1.zip",
        renamed="[SomeArtist] 2.zip",
    ),
    Shape(
        key="fullwidth",
        label="全角括号与全角字母（NFKC 边界）",
        dir_name="社团Ａ",
        file_name="［社团Ａ］作品.zip",
        renamed="［社团Ａ］作品二.zip",
    ),
    Shape(
        key="mixed_script",
        label="繁体与日文新字体混排（字形折叠边界）",
        dir_name="南濱屋",
        file_name="[南濱屋 (南濱よりこ)] 種付ライセンス.zip",
        renamed="[南浜屋 (南浜よりこ)] 種付ライセンス.zip",
    ),
    Shape(
        key="ampersand",
        label="含 & # % 等易被转义的字符",
        dir_name="A&B",
        file_name="[A&B] 作品 #1 100%.zip",
        renamed="[A&B] 作品 #2 100%.zip",
    ),
    Shape(
        key="spaces",
        label="连续空格与名字尾部的空格",
        dir_name="社团 甲",
        file_name="[社团  甲] 作品 .zip",
        renamed="[社团  甲] 作品二 .zip",
    ),
    Shape(
        key="long_name",
        label="接近 Windows 长度上限的长名字",
        dir_name="社" * 30,
        file_name="[" + "社" * 30 + "] " + "标" * 60 + ".zip",
        renamed="[" + "社" * 30 + "] " + "标" * 58 + "二.zip",
    ),
]

# 暂时不收的形态：写清原因，别让下一个人以为是漏了
SKIPPED_SHAPES = {
    "trailing_dot_space": "Windows 会静默吃掉结尾的空格/点，必须用 \\\\?\\ 前缀创建；"
                          "现有测试基建（pathlib + abspath）全程不支持该前缀",
    "short_8_3": "需要 NTFS 8.3 名开启且 fsutil 可查，依赖机器配置",
    "over_max_path": "超过 260 字符的路径需要 LongPathsEnabled 策略或 \\\\?\\ 前缀",
    "readonly_file": "只读属性在改名/移动时不阻断（Windows 允许），价值低于成本",
    "locked_file": "需要常驻句柄模拟 WinError 32，属并发场景，应单独一组测试",
}


def usable_shapes(root):
    """过滤出本机能建的形态：[(Shape, None)] 或 [(Shape, skip 原因)]。"""
    out = []
    for s in SHAPES:
        if s.can_build(root):
            out.append((s, None))
        else:
            out.append((s, "本机无法创建该形态（%r）" % s.dir_name))
    return out


def shape_id(s):
    return s.key
