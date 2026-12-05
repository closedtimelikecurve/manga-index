# -*- coding: utf-8 -*-
"""换源监视面板的初始化守卫（3.9.15）。

报障：「替换下载的监控面板无法实现初始化了」。两个叠加原因都出在 3.9.13 之后：
  * 替换成功不再自动跳走 → 同一目标重进时 `probe.replace` 被复用（`loaded=true`），
    `probeRefetchInit` 直接 return，而它是 `probeRefetchResume`（看板唯一数据来源）
    的**唯一调用点** → 看板永远是空的；
  * 换源会改名 → 任务快照里的 `work` 是旧名，刷新/回跳后对不上就接不上看板，
    历史任务的 `ok=true` 还会把 `done` 锁死，让用户没法再换一次。
"""
import os
import sys

sys.dont_write_bytecode = True
PROG_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROG_DIR)


def _js(name):
    with open(os.path.join(PROG_DIR, "static", "js", name), "r", encoding="utf-8") as f:
        return f.read()


def _fn(src, head):
    """截出一个函数的源码（到下一个顶层函数为止）。"""
    i = src.index(head)
    end = len(src)
    for marker in ("\nfunction ", "\nasync function "):
        k = src.find(marker, i + len(head))
        if k > 0:
            end = min(end, k)
    return src[i:end]


def test_resume_is_called_on_every_probe_render():
    """看板每次进页面都要接一次，不能受 init 的 loaded 守卫影响。"""
    probe = _js("probe.js")
    assert "probeRefetchResume(probe.replace);" in probe, \
        "renderProbe 没有在每次渲染时接上换源任务看板"
    body = _fn(probe, "function renderProbe(")
    assert body.index("probeRefetchInit()") < body.index("probeRefetchResume(")
    init = _fn(_js("proberefetch.js"), "async function probeRefetchInit()")
    assert "probeRefetchResume" not in init, \
        "resume 挂在 init 里：复用 probe.replace 时 loaded=true 会把它整个跳过"


def test_resume_accepts_renamed_target_and_never_locks_done():
    """改名后的三个名字都要认；历史任务的 ok 不能把按钮锁死。"""
    body = _fn(_js("proberefetch.js"), "async function probeRefetchResume(r)")
    assert "jb.workNow !== r.work" in body and "jb.nameNew !== r.work" in body, \
        "改名后任务快照的 work 仍是旧名，刷新就接不上看板"
    assert "exrfPaint()" in body, "看板没有被初始化"
    assert "r.done = true" not in body, \
        "历史任务不该锁死按钮：用户重新点「重新获取」就是想再换一次"
