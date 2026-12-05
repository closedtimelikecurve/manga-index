# -*- coding: utf-8 -*-
"""双端两条体验修正的守卫：

① 顶部功能栏必须是实色——用户第三次报"还是有透明度"，根因是首页搜索栏用主副色
   0x33 渐变、分区搜索栏干脆没底色（背景图直接透上来）；
② 扫码必须是**实时取景逐帧识别**，不是"拉起相机拍一张照片再识图"。

断言全部针对源码文本（本仓库没有真机/模拟器，UI 行为靠结构守卫 + 编译兜底）。
"""
import os
import re

PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KT_DIR = os.path.join(PROG_DIR, "android", "app", "src", "main", "java", "com", "biblioteca", "reader")


def _kt(name):
    with open(os.path.join(KT_DIR, name + ".kt"), encoding="utf-8") as f:
        return f.read()


def _kt_code(name):
    src = _kt(name)
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"(?m)//[^\n]*$", "", src)


# ---------- ① 顶栏实色 ----------

def test_top_bars_are_tinted_but_opaque():
    """功能栏既要"有颜色"，又不能靠半透明（半透明 = 背景图透上来）。

    一刀切成实色 `CARD_BG`，结果颜色没了、只剩近黑紫底（用户嫌难看）；
    统一走 `barTint()`：主副色 `compositeOver(CARD_BG)` 后是**不透明**色，
    视觉上等于旧版"染色渐变"，但背景透不过来。所以这里同时守两件事：
    必须用 barTint，且源码里不许再出现 0x33/0x22 这类半透明染色。"""
    common = _kt_code("FeaturesCommon")
    assert "internal fun barTint(" in common, "缺少不透明染色助手"
    assert "compositeOver(CARD_BG)" in common, "barTint 没有压进不透明底色（仍会透）"
    # 3.7.142：一级三屏的搜索栏合并成 Level1TopBar（RegionSearchBar.kt），
    # 首页/续读/喜爱不再各自画功能栏 —— 上色只在这一处守，另加"不许再塞回页面"。
    for name in ("RegionSearchBar",):
        code = _kt_code(name)
        assert "barTint(" in code, "%s 的功能栏没上色（会退回近黑紫底）" % name
        assert "copy(alpha = 0x33" not in code and "copy(alpha = 0x22" not in code,             "%s 又用半透明给功能栏染色（背景会透上来）" % name


def test_level1_top_bar_is_uniform_across_tabs():
    """一级三屏顶栏是同一条，且并入全 App 统一外壳（3.7.144 定规格 / 3.7.145 收壳）。

    事故：合并前首页是"8dp 内边距 + 0.22 浓度"、续读/喜爱是"4dp + 0.16"，两套外观在各自
    页面里都能自洽；3.7.142 合并后并排放在 pager 上就露馅了——用户："首页的更宽，
    其他一级页的更窄"。现按用户口径统一：高度 4dp、颜色 0.22，且不许再按 tab 分叉。
    """
    code = _kt_code("RegionSearchBar")
    body = code[code.index("internal fun Level1TopBar("):]
    body = body[:body.index(chr(10) + "}")]   # 只取 Level1TopBar 本体（二级页另有 RegionSearchBar）
    assert "AppTopBarShell {" in body, "一级顶栏没走统一外壳（底色/内边距/行高会再分叉）"
    assert "0.16f" not in body, "顶栏又按 tab 分叉成淡带（用户要求颜色统一为首页）"
    assert "if (home)" not in body, "顶栏还按 home 分支改规格（用户要三屏一致）"
    assert "padding(" not in body or "vertical" not in body, "顶栏又自己写内边距了（应交给外壳）"


# ---------- ② 实时扫码 ----------

def test_scan_uses_live_preview_and_frame_analysis():
    scan = _kt_code("QrScannerScreen")
    for token in ("ProcessCameraProvider", "Preview.Builder", "ImageAnalysis.Builder",
                  "setAnalyzer", "STRATEGY_KEEP_ONLY_LATEST"):
        assert token in scan, "实时取景链路缺少：%s" % token
    assert "PlanarYUVLuminanceSource" in scan, "应直接读 Y 平面逐帧解码（省一次整帧转换）"
    assert "unbindAll" in scan, "关掉取景页必须解绑相机，否则灯一直亮"


def test_qr_connect_no_longer_takes_photos():
    """旧的 TakePicture（拍照→落盘→识图）必须消失，改成打开取景层。"""
    qr = _kt_code("QrConnect")
    assert "TakePicture" not in qr, "还在用拍照后识图"
    assert "QrScanScreen" in qr and "Dialog" in qr, "主按钮没有打开实时取景层"
    assert "parsePairPayload" in qr, "配对内容解析被拆散/丢失"


def test_camera_permission_and_dependency_declared():
    manifest = open(os.path.join(PROG_DIR, "android", "app", "src", "main",
                                 "AndroidManifest.xml"), encoding="utf-8").read()
    assert 'android.permission.CAMERA' in manifest, "缺 CAMERA 权限（实时扫码起不来）"
    gradle = open(os.path.join(PROG_DIR, "android", "app", "build.gradle.kts"),
                  encoding="utf-8").read()
    for artifact in ("camera-core", "camera-camera2", "camera-lifecycle", "camera-view"):
        assert "androidx.camera:%s" % artifact in gradle, "缺少 CameraX 依赖：%s" % artifact
