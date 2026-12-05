# -*- coding: utf-8 -*-
"""services/server.py —— 进程入口：参数解析、端口绑定、启动横幅、服务器主循环（从 app.py 抽出）。

`main()` 只做编排：解析参数 → 覆盖内存里的 CFG（**绝不落盘**，`--root`/`--port` 都只影响本进程）
→ 打印横幅 → 绑端口（waitress，缺失时回退 werkzeug dev server）→ 恢复 LIB 快照 → 后台首扫 → serve_forever。

三条铁律（改动前务必读）：
  1. `--root` / `--port` 只改内存：任何后续 save_config 都会把"测试实例的临时目录/远程端口"
     写回 config.json，从而污染正式配置（两次真实故障都出自这里）。
  2. 非本机监听且未设 token 时必须自动生成并持久化 token，杜绝 0.0.0.0 裸奔。
  3. 端口被占用时：显式 --port 直接报错退出（双进程端口必须可预测）；未指定才 +1 漂移并落盘。
"""
import argparse
import os
import secrets
import shutil
import sys
import threading
import time

from werkzeug.serving import make_server


_BIND_RETRIES = 8          # 端口绑定的重试次数（见 _bind_one 的说明）
# 每次 1 秒（原来 0.25 秒，总窗口只有 2 秒）。旧进程还有活动连接时退出会拖到
# 3 秒以上，2 秒不够 → bind 失败 → 面板整体消失。正常启动第一次就成功，加宽零代价。
_BIND_WAIT = 1.0


def main():
    """进程入口：日志 → 参数 → 覆盖内存配置 → 横幅 → 绑端口 → 恢复快照 → 后台首扫 → 主循环。

    结构：六个阶段各自成函数（cc 31→3），顺序即语义——
    **参数先落到内存 CFG，再绑端口，最后才打印"已启动"的 URL**，
    否则页面上给的地址可能指向另一个实例（的真实故障）。
    """
    import app
    app.setup_logging()      # 3.3.0：panel.log 轮转日志（未处理异常/扫描/同步失败可见）
    app.log.info("面板 %s 启动（waitress=%s）", app.PANEL_VERSION, app._WAITRESS_OK)
    # 启动清理：上次会话可能遗留的分块上传临时目录
    shutil.rmtree(app.UPLOAD_TMP, ignore_errors=True)
    _prune_apk_releases()
    _register_exit_cleanup()

    args = _build_parser().parse_args()
    token_hint = _apply_cli(args)
    # 词条名单：出厂种子只在 config 里**缺席**时写一次（写过就以 config 为准，
    # 用户删光也不回填），随后把结果推给解析层。必须在 import 之后、首次解析之前。
    app._seed_term_lists()
    app._apply_term_lists()
    _reset_stdout()
    _print_banner(app.CFG.get("root", ""), token_hint)

    srv, url = _bind_server(args)
    if srv is None:
        return
    _print_ready(url)
    _boot_restore()          # 快照恢复要先于第一个 /api/library 请求
    threading.Thread(target=_initial_scan, daemon=True).start()
    _serve(srv)


def _register_exit_cleanup():
    """退出前清空封面缓存——**只在服务进程注册**。

    为什么不在 `crawl_probe` 模块顶层注册：那样任何 `import app` 的短命进程（面板自检的
    `python -c "import app"` 子进程、pytest、一次性脚本）在退出时都会清空线上缓存。
    2026-10-31 实测踩到：点一次一键重启，缓存被清、服务还没起来——排查时先怀疑了半天
    端口竞争，其实是自检子进程退出时替你把缓存清了。

    强杀（taskkill /F）不会执行 atexit，那种情况靠 `_CACHE_MAX_BYTES` 上限兜底。
    """
    import app
    import atexit
    try:
        from services.crawl_probe import _purge_cache
    except Exception:
        app.log.exception("退出清理注册失败（封面缓存将留到下次启动）")
        return
    atexit.register(_purge_cache)


def _prune_apk_releases(keep=1):
    """`app_releases/` 只保留最新 `keep` 个 APK（按 mtime），启动时兜一道。

    项目纪律是"同刻只留 1 个派发包"，实现方式是 `scripts/dispatch_apk.bat` 里
    `del *.apk` 再拷新的——**全靠人记得跑脚本**，忘了就攒一堆 18MB 的旧包。
    用户 2026-10-31 说「给它留个程序保证每次只留一个，人工不觉得麻烦吗」，
    于是把这条纪律挪进启动流程：程序保证，不依赖记性。

    只删 `.apk`；目录里别的东西不碰。删失败（被占用/只读）就跳过，不影响启动。
    """
    import app
    d = app.APP_RELEASES_DIR
    items = []
    try:
        names = os.listdir(d)
    except OSError:
        return
    for n in names:
        if not n.lower().endswith(".apk"):
            continue
        p = os.path.join(d, n)
        try:
            items.append((os.path.getmtime(p), p))
        except OSError:
            continue
    items.sort(key=lambda x: x[0], reverse=True)     # 新 → 旧
    for _mt, p in items[keep:]:
        try:
            os.unlink(p)
            app.log.info("启动清理：删除旧派发包 %s", os.path.basename(p))
        except OSError:
            continue


def _build_parser():
    """命令行参数（--root/--port/--name 只影响本进程内存，不落盘）。"""
    parser = argparse.ArgumentParser(description="禁书目录 Index - 本地同人志文库 Web 系统")
    parser.add_argument("--root", help="文库根目录（覆盖配置文件）")
    parser.add_argument("--port", type=int, help="端口（覆盖配置文件）")
    parser.add_argument("--name", help="文库名称（覆盖配置文件）")
    parser.add_argument("--import-only", action="store_true",
                        help="仅导入模式：只开放 作品导入 / 爬虫管理 界面与功能")
    parser.add_argument("--open-browser", action="store_true",
                        help="[已下线] 3.9.50 起不再自动打开系统浏览器（由 Index Desktop.exe "
                             "的窗口承载页面）；仅为兼容旧脚本保留，传了也不起作用")
    parser.add_argument("--no-browser", action="store_true",
                        help="[已下线] 同上，保留为空操作：旧脚本与 scripts/test_panel.py 仍在传")
    parser.add_argument("--token", help="远程访问令牌：设置后所有数据接口需携带 X-Token（保存进 config.json）")
    parser.add_argument("--host", default="127.0.0.1",
                        help="监听地址：供手机/远程访问时用 0.0.0.0（务必配合 token 鉴权）")
    parser.add_argument("--safe-images", action="store_true",
                        help="测试模式（3.6.118）：封面/页面/探针封面全部替换为占位图——"
                             "截图/录屏不暴露内容（启动器「测试模式」卡自动携带）")
    return parser


def _apply_cli(args):
    """把命令行覆盖项写进**内存**配置，必要时自动生成远程 token。
    返回自动生成的 token（没有则 None），供横幅提示。"""
    import app
    if args.import_only:
        app.IMPORT_ONLY = True          # 标量仍由 app 持有（唯一事实源）
    if args.safe_images:
        app.SAFE_IMAGES = True          # 内存标志，不落 config（只影响本进程）
    if args.token:
        app.CFG["token"] = args.token.strip()
        app.save_config(app.CFG)
    if args.root:
        # 修复：`--root` 与 `--port` 同纪律——只覆盖**本进程内存**，绝不落盘。
        # 以前它会经后续任意 save_config（端口兜底/设置保存/画师映射）写回 config.json，
        # 于是"带 --root 起的测试实例"会把正式配置的文库根改成测试目录。
        app.CFG["root"] = os.path.abspath(os.path.expanduser(str(args.root).strip()))
    if args.port:
        # 显式端口（面板本地/远程进程都传 --port）只记录到内存供 /api/config 显示，
        # 绝不写进 CFG——否则本进程后续任何 save_config 都会把绑定端口写回 config.json。
        app.CFG_PORT_BIND = args.port
    if args.name:
        app.CFG["name"] = args.name
    return _ensure_remote_token(args)


def _paired_devices_exist():
    """`_state/pair_devices.json` 里有没有设备（只看条数，不碰哈希）。"""
    try:
        from common import STATE_DIR
        from services import pair_devices
        return bool(pair_devices.list_devices(STATE_DIR))
    except Exception:
        return False


def _ensure_remote_token(args):
    """远程模式强制鉴权：非本机监听且未设置 token 时，自动生成强随机 token 并持久化，
    杜绝 0.0.0.0 无鉴权裸奔（P1-1）。返回新 token 或 None。"""
    import app
    host = str(args.host or "127.0.0.1")
    if host in ("127.0.0.1", "localhost") or (app.CFG.get("token") or "").strip():
        return None
    # 主令牌可以为空（只靠扫码配对的设备令牌鉴权）。若此时仍强行生成，
    # 用户"删掉主令牌"就会被每次启动悄悄恢复——所以先看有没有已配对设备。
    if _paired_devices_exist():
        return None
    app.CFG["token"] = "bks-" + secrets.token_hex(12)
    app.save_config(app.CFG)
    return app.CFG["token"]


def _reset_stdout():
    """控制台编码兜底（pythonw / 非 UTF-8 终端下中文不乱码）。"""
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    # 注：不再用 os.system("title ...") 设控制台标题——pythonw / CREATE_NO_WINDOW
    # 启动时进程没有控制台，os.system 会现场分配一个**可见的 cmd 窗口**（3.2.7 移除）。


def _print_banner(root, token_hint):
    """启动横幅：根目录有效性 / 词条库规模 / 可选依赖 / 远程 token 提示。"""
    import app
    print("=" * 58, flush=True)
    print("  禁书目录 Index  (Index)", flush=True)
    print("=" * 58, flush=True)
    if app.IMPORT_ONLY:
        print("  ★ 仅导入模式：开放「作品导入」与「爬虫管理」界面与功能", flush=True)
    print("  根目录 : " + (root or "(未设置)"), flush=True)
    print("  是否有效: " + ("是" if os.path.isdir(root) else "否（可在网页右上角“设置”中修改）"), flush=True)
    print("  原作标签库: " + f"{len(app.state.originals)} 个（可在网页设置或 config.json 扩展）", flush=True)
    print("  pillow : " + ("已安装（封面缩略图）" if app.PIL_OK else "未安装（建议 pip install pillow）"), flush=True)
    print("  rarfile: " + ("已安装" if app.RAR_AVAILABLE else "未安装（.rar/.cbr 封面不可用）"), flush=True)
    if token_hint:
        print("  ★ 远程模式未设置 token，已自动生成并写入 config.json：", flush=True)
        print("    " + token_hint, flush=True)
        print("    请在手机端首次访问时输入此令牌。", flush=True)
    print("-" * 58, flush=True)


def _make_server(port, host):
    """3.3.0：waitress 生产 WSGI 服务器（无连接/线程上限、慢客户端不长期占线程）；
    未安装时回退 werkzeug dev server，行为不变。

    **代理头（安全关键）**：waitress 默认 `clear_untrusted_proxy_headers=True`
    且 `trusted_proxy=None`，会把所有 `X-Forwarded-*` **一律清掉**。远程访问改由
    Tailscale serve 终结 TLS 后，后端因此完全看不到真实客户端，`remote_addr` 恒为
    127.0.0.1 —— 鉴权把它当"本机"直接放行，实测无令牌 `GET /api/library` 返回 200 全量数据。

    这里只信任来源为 **127.0.0.1** 的连接（tailscaled / 本机 nginx 都是这个来源），
    并显式把 `x-forwarded-for` 加入可信头——默认只保留 `x-forwarded-proto`，
    `for` 被清掉的话同样判不出真实客户端。局域网直连者 remote_peer 不是回环，
    其伪造的转发头照旧被清除，无法冒充本机。
    """
    import app
    if app._waitress_create is not None:
        return app._waitress_create(
            app.app, host=host, port=port, threads=8,
            trusted_proxy="127.0.0.1",
            trusted_proxy_count=1,
            trusted_proxy_headers={"x-forwarded-for", "x-forwarded-proto"})
    return make_server(host, port, app.app, threaded=True)


def _bind_one(port, host, strict=False):
    """绑定单个端口（最多重试约 2 秒）；失败返回 None（strict 时打印错误）。

    **为什么要有重试**：Windows 上 `os.execv` 不是 POSIX 那种原地替换，而是"新进程起来 +
    旧进程退出"，两者有短暂重叠。一键重启时新进程立刻 bind 会撞上还没释放的监听 socket
    → `OSError` → 面板整体消失（2026-10-31 实测踩到一次，重启后 8766 直接没人监听）。
    重试把这段重叠吃掉；正常启动第一次就成功，零代价。
    """
    for i in range(_BIND_RETRIES):
        try:
            return _make_server(port, host)
        except OSError:
            if i + 1 < _BIND_RETRIES:
                time.sleep(_BIND_WAIT)
    if strict:
        print(f"  [错误] 端口 {port} 被占用，无法启动。", flush=True)
        _wait_enter()
    return None


def _wait_enter():
    """错误提示后的"按回车键退出"——**只在交互终端里等**。

    非交互场景（启动器拉起的后台进程、`os.execv` 自重启）stdin 不是 tty，`input()`
    会抛 EOFError 把进程打崩，连错误都来不及进日志。所以先判 isatty，等不了就直接返回。
    """
    try:
        if sys.stdin is not None and sys.stdin.isatty():
            input("按回车键退出…")
    except (EOFError, OSError, ValueError):
        return          # stdin 已关闭/被重定向：没人能按回车，直接走，别把进程带崩


def _bind_drift(port0, host):
    """未指定端口：从 port0 起最多试 20 个；漂移后**落盘**（面板/启动脚本读的端口要一致）。"""
    import app
    for p in range(port0, port0 + 20):
        srv = _bind_one(p, host)
        if srv is None:
            continue
        app.CFG["port"] = p
        if p != port0:
            # 修复：这段兜底只在"没传 --port 的自动漂移"分支里才该跑——
            # 从前它挂在 if/else 之外，凡显式传端口都会进来，无条件 save_config(CFG) 一次：
            # 白写盘，还把本进程的 --root 覆盖顺带写进 config.json。
            app.save_config(app.CFG)
            print(f"  [提示] 端口 {port0} 被占用，已改用 {p} 并写入 config.json", flush=True)
        return srv
    print(f"  [错误] 端口 {port0}-{port0 + 19} 均被占用，无法启动。")
    _wait_enter()
    return None


def _bind_server(args):
    """绑端口并算出访问 URL；失败返回 (None, None)（已提示用户）。

    显式 --port 严格只用该端口（面板远程进程必须可预测，不漂移、不写回 config）；
    未指定才在 +20 范围内漂移。
    """
    import app
    port0 = int(args.port or app.CFG.get("port", app.PORT))
    host = str(args.host or "127.0.0.1")
    if args.port is not None:
        srv = _bind_one(port0, host, strict=True)
        if srv is None:
            return None, None
        # 显式端口要回写内存 CFG["port"]——否则页面 URL 与 /api/config 里的
        # port 仍旧读 config.json 的旧值（实测 `--port 8520` 实际绑 8520、打印却是
        # http://127.0.0.1:8765/，会把人指到另一个（可能在跑的）实例上）。只改内存、不落盘。
        app.CFG["port"] = port0
    else:
        srv = _bind_drift(port0, host)
        if srv is None:
            return None, None
    return srv, _access_url(host)


def _access_url(host):
    """访问地址（本机 / 远程两种文案；仅导入模式追加 #/import）。"""
    import app
    port = app.CFG["port"]
    if host in ("127.0.0.1", "localhost"):
        url = f"http://127.0.0.1:{port}/"
    else:
        url = (f"http://127.0.0.1:{port}/（本机）｜ "
               f"局域网/虚拟网访问 http://<本机IP>:{port}/")
    return url + ("#/import" if app.IMPORT_ONLY else "")


def _print_ready(url):
    """服务已绑定的提示（这三行之后就是阻塞的主循环）。"""
    print(f"  已启动：{url}", flush=True)
    print("  本地快照命中时秒开；首次安装或文库有变动才在后台扫描，页面照常可用", flush=True)
    print("  按 Ctrl+C 停止服务", flush=True)
    print("=" * 58, flush=True)


def _boot_restore():
    """启动同步恢复 LIB 快照（实测 <0.5s），先于第一个 /api/library 请求。

    失败/无快照一律静默回退：_initial_scan 照常跑全量扫描，行为与旧版一致。
    """
    import app
    from services import boot_cache
    t0 = time.time()
    try:
        data = boot_cache.restore()
    except Exception:
        app.log.exception("恢复启动快照失败（回退全量扫描）")
        return
    if data is not None:
        app.log.info("启动快照恢复：%s（%.0f ms）",
                     boot_cache.summary(), (time.time() - t0) * 1000)


def _post_boot_cleanup():
    """启动清理：只碰缓存/备份目录，与 LIB 是否可用无关。"""
    import app
    try:
        app.purge_video_tmp()
        app.prune_thumb_cache()
        app.prune_low_cache()
        from services import rescue
        rescue.startup_sweep()          # 3.9.34：换源备份只涨不落，按保留策略收一遍
    except Exception:
        app.log.exception("启动清理缓存失败")


def _inbox_sync_quiet():
    """收件箱登记（含爬虫落盘）。失败只记日志，不打断启动。"""
    import app
    try:
        app._inbox_sync()
    except Exception:
        app.log.exception("收件箱同步失败（_inbox 内的待确认作品可能未登记）")


def _resume_refswap():
    """接着等上次会话遗留的"换源替换待落地"（3.9.12）。

    旧包被阅读器占着时，新包会进 `_state/refswap/` 排队（见 services/refswap.py）。
    进程重启不该让它们永远停在队列里：这里续上后台重试，占用一消失就自动完成。
    """
    import app
    try:
        from services import extlib_refetch as ref
        n = ref.resume_pending()
        if n:
            app.log.info("换源替换：启动时落地 %d 部延后替换", n)
    except Exception:
        app.log.exception("续跑延后替换失败（不影响启动）")


def _initial_scan():
    """后台首扫：快照命中且树指纹一致 → 整轮扫描全跳过。

    本地 8765 / 远程 8766 各是独立进程，以前两边都要各自扫一遍；现在都从
    同一份快照秒起，只有文库真的变了才在后台重扫（旧数据继续服务，用户不等待）。
    慢活（缓存清理、收件箱同步）排在 LIB 可用之后，不占启动关键路径。
    """
    import app
    from services import boot_cache
    _post_boot_cleanup()
    _resume_refswap()        # 3.9.12：接着等上次没落地的换源替换（后台重试，不挡启动）
    if app.state.lib["data"] is not None and boot_cache.verify():
        print("  已从本地快照恢复：%s（文库无变化，跳过扫描）" % boot_cache.summary(),
              flush=True)
        app.log.info("启动快照指纹一致，跳过全量扫描")
        _inbox_sync_quiet()
        return
    _inbox_sync_quiet()      # 与原顺序一致：全量扫描前先把收件箱里的新文件登记好
    try:
        if app.state.lib["data"] is None:
            lib = app.get_library(force=True)      # 首装 / 快照失效：必须扫一次才有数据
            n_g = len(lib["groups"])
            n_w = sum(len(g["works"]) for g in lib["groups"])
            print(f"  扫描完成：{n_g} 个社团 / {n_w} 部作品（{lib['scan_ms']} ms）",
                  flush=True)
        else:
            app._kick_rescan()                     # 文库有变化：后台刷新，页面继续用旧数据
            print("  文库有变化，已在后台刷新（当前页面继续使用本地快照）", flush=True)
    except Exception as e:
        print(f"  扫描出错：{e}", flush=True)


def _serve(srv):
    """主循环（阻塞至 Ctrl+C）：waitress 走 run()，werkzeug 回退走 serve_forever()。"""
    try:
        if hasattr(srv, "serve_forever"):
            srv.serve_forever()        # werkzeug 回退路径
        else:
            srv.run()                  # waitress：asyncore 主循环
    except KeyboardInterrupt:
        print("\n  已停止。")
    finally:
        try:
            srv.server_close()
        except Exception:
            pass
