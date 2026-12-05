# -*- coding: utf-8 -*-
"""控制台页与打包清单的一致性守卫。

这条规则在 AGENTS.md 里是" ?v= 漏一个就白屏"的桌面壳版本：`desktop/AppShell.spec`
的 `UI_FILES` 是**手写清单**，PyInstaller 只跟踪 Python import、不认 `file://` 引用，
所以新加一个 `<script>` 却忘了补清单，源码态一切正常、打包后点了没反应——
而这类问题只在装了 exe 的机器上暴露，回归成本极高（3.9.46 加 `settings.js` 时正是这条）。

守两件事：
  1. `control.html` 里引用的每个本地文件（css/js）都在 `UI_FILES` 里；
  2. `UI_FILES` 里的每个文件都真实存在（改名后忘了同步的表现是打包期才报错）。
"""
import os
import re

PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(PROG_DIR, "desktop", "ui")
SPEC = os.path.join(PROG_DIR, "desktop", "AppShell.spec")

REF = re.compile(r'(?:src|href)="([\w.-]+\.(?:css|js))"')


def _ui_files():
    with open(SPEC, encoding="utf-8") as f:
        text = f.read()
    block = re.search(r"UI_FILES\s*=\s*\(([^)]*)\)", text)
    assert block, "AppShell.spec 里找不到 UI_FILES，清单被改成别的写法了？"
    return set(re.findall(r'"([\w.-]+)"', block.group(1)))


def _referenced():
    with open(os.path.join(UI, "control.html"), encoding="utf-8") as f:
        return set(REF.findall(f.read()))


def test_every_referenced_asset_is_packed():
    missing = _referenced() - _ui_files()
    assert not missing, "control.html 引用了但没进 AppShell.spec 的 UI_FILES：%s" % sorted(missing)


def test_every_packed_asset_exists():
    missing = [n for n in _ui_files() if not os.path.exists(os.path.join(UI, n))]
    assert not missing, "UI_FILES 里列了不存在的文件：%s" % sorted(missing)


def test_settings_hooks_are_wired():
    """设置面板的三处接线缺一不可：入口按钮、遮罩本体、脚本标签。

    只查存在性，不查行为——行为靠人点一次；但这三处任一遗漏都是"点了完全没反应"，
    而在 file:// 页面上连报错都不会有（脚本没加载 = 没有 window.onerror）。
    """
    with open(os.path.join(UI, "control.html"), encoding="utf-8") as f:
        html = f.read()
    for anchor in ('id="btn-settings"', 'id="settings"', 'id="set-body"',
                   'id="set-ok"', 'id="set-reset"', 'src="settings.js"'):
        assert anchor in html, "control.html 缺少 %s" % anchor
    # 脚本顺序有语义（共享全局词法环境）：settings.js 必须排在 control.js 之后，
    # 因为它要覆盖 control.js 定义的 PREFS 与 restartPoll。
    assert html.index('src="control.js"') < html.index('src="settings.js"')


def test_login_autostart_is_wired():
    """开机自启那一组：前端开关、即时写注册表的回调、后端方法名，三处必须对得上。

    这条守的是"名字对不上"这类静默故障：`settings.js` 调 `api().set_run_at_login(...)`，
    而 `api.py` 里要是叫 `set_login`，得到的是一次 `undefined is not a function`——
    在打包后的 WebView 里既不弹错也不写日志，表现就是"勾了没反应"。
    """
    with open(os.path.join(UI, "settings.js"), encoding="utf-8") as f:
        js = f.read()
    for anchor in ("set-login", "set-min", "onLoginToggle", "set_run_at_login",
                   "loginHtml"):
        assert anchor in js, "settings.js 缺少 %s（开机自启没接上）" % anchor
    # 勾选框必须绑到即时回调，而不是等「保存」：注册表可能被拦，失败要当场看见。
    assert "login.onchange = onLoginToggle" in js
    with open(os.path.join(PROG_DIR, "desktop", "api.py"), encoding="utf-8") as f:
        py = f.read()
    assert "def set_run_at_login" in py, "api.py 里没有 set_run_at_login"
    assert "def _login_info" in py, "api.py 里没有 _login_info（面板拿不到实时状态）"
