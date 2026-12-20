"""Hortus（数字花园）—— 唯一入口：只做装配与启动，不放业务逻辑。

用法：
    python main.py              # 默认：原生窗口（自绘标题栏 + 内置浏览器标签页）
    python main.py --window     # 同默认；保留给脚本 / 老命令
    python main.py --native     # 同 --window（历史别名）
    python main.py --app        # Edge「应用窗口」（无地址栏/标签栏，但没有内置浏览器）
    python main.py --browser    # 起本地服务，用默认浏览器的普通标签页打开
    python main.py --no-open    # 只起服务，自己决定用哪个浏览器打开
    python main.py --force      # 上一个实例卡住时也照起（会同时跑两份，慎用）
    python main.py --headless   # 只加载数据并跑只读自检，不打开界面
    python main.py --pywebview  # 实验路径：pywebview 独立窗口（无内置浏览器）

为什么要有原生宿主：
    Chromium 不允许把第三方网页塞进 iframe（X-Frame-Options / frame-ancestors），
    而浏览器要做成同一窗口里的一个标签页——Edge --app 只能另开窗口，做不到；
    pywebview 一个窗口只有一块 WebView2，也叠不了第二块。
    所以无边框窗口由本进程自己起（见 app/platform/native_host.py），浏览器页面
    是宿主导出的覆盖层。这个原生宿主现在是默认路径；`--app` 仍保留为零依赖、
    启动更快的 Edge 应用窗口外壳（代价是没有内置浏览器）。

为什么不用 pywebview 做主路径：
    本机实测 WebView2 运行时是装着的（155.x），但 pywebview 起窗时
    `CoreWebView2` 始终为 None（报 "Main window failed to start"），窗口只有壳、
    内容区永久空白。改用 Edge 的 --app 模式：同一个 Chromium 内核，但没有地址栏、
    没有标签栏、任务栏独立图标，外观上就是独立软件，且零额外依赖。
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

from app.bootstrap import build
from app.config import CONFIG, WEB_DIR, ensure_dirs
from app.data.content_warm import warm as warm_contents
from app.logging_setup import setup_logging
from app.platform import instance_gate, lifecycle
from app.platform.http_server import WebServer
from app.platform.instance import (claim_instance, find_running, find_stuck,
                                   release_instance, wake_window)
from app.platform.instance_lock import acquire_lock, release_lock
from app.services import data_version

logger = logging.getLogger(__name__)

APP_WINDOW_SIZE = "1360,900"


def _say(msg: str) -> None:
    """CLI 输出。用 stdout 而非 print，避免与调试残留混淆（禁区 5）。

    pythonw 启动时没有控制台，sys.stdout 为 None —— 直接写会抛异常，这里静默跳过。
    """
    if sys.stdout is None:
        return
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


def find_edge() -> Path | None:
    """找 Edge 可执行文件。找不到就回退到默认浏览器的普通标签页。"""
    roots = [os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
             os.environ.get("LOCALAPPDATA")]
    for root in roots:
        if not root:
            continue
        exe = Path(root) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if exe.exists():
            return exe
    for name in ("msedge.exe", "chrome.exe"):
        found = subprocess.run(["where", name], capture_output=True, text=True,
                               check=False).stdout.strip().splitlines()
        if found:
            return Path(found[0])
    return None


def app_profile_dir() -> Path:
    """应用窗口用独立 profile：任务栏图标独立、设置不被日常浏览影响。"""
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    path = Path(base) / "DigitalGardenV2" / "app-profile"
    path.mkdir(parents=True, exist_ok=True)
    return path


def open_app_window(url: str) -> subprocess.Popen | None:
    """用 Edge 的 --app 模式开一个没有地址栏/标签栏的独立窗口。"""
    edge = find_edge()
    if edge is None:
        return None
    args = [
        str(edge),
        f"--app={url}",
        f"--user-data-dir={app_profile_dir()}",
        f"--window-size={APP_WINDOW_SIZE}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=msEdgeSplitScreen",
    ]
    try:
        return subprocess.Popen(args, close_fds=True,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        _say(f"[应用窗口] 启动失败：{exc}")
        return None


# -- 启动参数 -------------------------------------------------------------
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Hortus（数字花园）")
    p.add_argument("--no-open", action="store_true", help="只起服务，不自动打开界面")
    p.add_argument("--window", action="store_true",
                   help="原生窗口：自绘标题栏 + 内置浏览器标签页（默认）")
    p.add_argument("--native", action="store_true",
                   help="同 --window（保留给脚本 / 老命令）")
    p.add_argument("--app", action="store_true",
                   help="Edge 应用窗口（无地址栏，但没有内置浏览器）")
    p.add_argument("--browser", action="store_true",
                   help="用默认浏览器的普通标签页打开")
    p.add_argument("--headless", action="store_true", help="只加载数据并自检")
    p.add_argument("--pywebview", action="store_true", help="实验：pywebview 独立窗口")
    p.add_argument("--debug", action="store_true", help="pywebview 模式下打开开发者工具")
    p.add_argument("--force", action="store_true",
                   help="明知有卡住的实例也另起一个（会同时跑两份，慎用）")
    return p.parse_args(argv)


def run_headless(container) -> int:
    """只读自检：证明数据能被正确读出来，不写任何东西。"""
    stats = container.stats
    _say(f"[数据] 节点 {stats['nodes']}（笔记 {stats['notes']} / 文件夹 {stats['folders']}）"
         f"，顶层 {stats['roots']}，正文 {stats['contents']}")
    _say(f"[标签] 去重 {stats['tags']} 个，带标签节点 {stats['tagged']}")
    tree_resp = container.api.nodes_get_tree()
    tree = tree_resp["data"] if tree_resp.get("ok") else []
    _say(f"[树] 顶层节点 {len(tree)} 个，第一个：{tree[0]['name'] if tree else '（空）'}")
    detail = container.node_service.get_detail(tree[0]["id"]) if tree else None
    if detail:
        _say(f"[正文] 节点「{detail['node']['name']}」正文 {len(detail['content'])} 字"
             f"，面包屑 {len(detail['path'])} 级")
    hits = container.api.search_query({"q": "的", "limit": 3})
    n = len(hits["data"]) if hits.get("ok") else 0
    _say(f"[搜索] 关键词「的」命中（前 3 条）：{n}")
    tags = container.api.tags_tree()
    _say(f"[标签树] 顶层 {len(tags['data']) if tags.get('ok') else 0} 组")
    return 0


def start_server(container, mode: str = "edge"):
    """起本地服务并登记退出清理，返回 (页面地址, server)。三条界面路径共用。"""
    from app.api.bridge import attach_hub
    from app.platform.ws_hub import Hub

    hub = Hub(container.api)
    attach_hub(hub)
    from app.services.settings_service import boot_theme

    server = WebServer(WEB_DIR, CONFIG["http"]["host"], CONFIG["http"]["port"],
                       api=container.api, hub=hub,
                       attachments=container.attachment_service,
                       startpage=container.startpage_service,
                       favicons=container.favicon_service,
                       music=getattr(container, "music_service", None))
    url = server.start() + "?theme=" + boot_theme(container.store)
    lifecycle.register("instance_lock", release_lock)
    lifecycle.register("http_server", server.stop)
    lifecycle.register("instance_file", release_instance)
    _say(f"[服务] {url}")
    claim_instance(url, mode)
    return url, server


def wait_for_window(server) -> int:
    """等界面自己关掉（心跳断 / 关窗前 sendBeacon）或 Ctrl+C。"""
    stop = threading.Event()

    def on_gone(reason: str) -> None:
        _say(f"[退出] {reason}，服务随之停止")
        stop.set()

    server.watch_liveness(on_gone)
    try:
        while not stop.is_set():
            stop.wait(0.5)
    except KeyboardInterrupt:
        _say("[退出] 收到中断信号")
    finally:
        lifecycle.on_shutdown()
    return 0


def serve(container, open_browser: bool, app_mode: bool = True) -> int:
    """显式外壳：Edge 应用窗口（`--app`）或默认浏览器标签（`--browser`）。"""
    url, server = start_server(container)
    proc = open_app_window(url) if (open_browser and app_mode) else None
    if proc is not None:
        _say("[应用窗口] 已用 Edge 应用窗口打开（无地址栏，独立任务栏图标）")
    elif open_browser:
        opened = webbrowser.open(url)
        _say("[浏览器] 已请求打开默认浏览器" if opened
             else "[浏览器] 未能自动打开，请手动访问上面的地址")
    _say("[提示] 关闭界面即退出；终端里按 Ctrl+C 也可以")
    return wait_for_window(server)


def serve_native(container) -> int:
    """原生宿主：同一进程内两层 WebView2，浏览器是顶栏的一个 tab 页。

    顺序有讲究：先建窗口、再起服务、最后才导航。宿主起不来的话此时还没占端口，
    可以直接回退到 Edge 应用窗口，不会留下第二个服务。
    """
    from app.api.bridge import attach_window
    from app.platform.native_host import create_host, run_host
    from app.platform.window import ensure_taskbar_identity
    from app.platform.win_control import WinControl

    ensure_taskbar_identity()        # 必须在建窗之前：任务栏按 AUMID 取图标
    host = create_host()
    if host is None:
        _say("[原生壳] tkwebview 不可用，回退到 Edge 应用窗口")
        return serve(container, open_browser=True, app_mode=True)

    # window 传 None：原生宿主的推送走 ws 连接池（attach_hub），这里只需要
    # win_* 那层窗口控制。win_* 正是前端 titlebar.js 用来判定壳模式的接口。
    attach_window(None, WinControl(host.window))
    url, server = start_server(container, mode="native")
    host.hub = server.hub            # 按键旁听走 ws 推送，不再同步 eval 到应用页
    _say("[原生壳] 已启用内置浏览器标签页")
    host.load(url)
    try:
        return run_host(host)
    finally:
        lifecycle.on_shutdown()


def serve_window(container, debug: bool) -> int:
    """实验路径：pywebview 独立窗口加载同一个 http 地址。"""
    from app.api.bridge import attach_window
    from app.platform.window import create_window, run_loop
    from app.platform.win_control import WinControl

    url, server = start_server(container, mode="pywebview")
    window = create_window(container.api, url, CONFIG["window"])
    if window is None:
        _say("[窗口] pywebview 不可用，改用 Edge 应用窗口")
        if open_app_window(url) is None:
            webbrowser.open(url)
        return wait_for_window(server)

    attach_window(window, WinControl(window))
    try:
        run_loop(debug=debug)
    finally:
        lifecycle.on_shutdown()
    return 0


def _alert(msg: str) -> None:
    """没有控制台时（双击 pythonw 启动）用系统消息框说话。

    pythonw 下 `sys.stdout` 是 None，`_say` 等于什么都不做。守卫拦下启动却不出声，
    用户只会以为「双击没反应」，然后反复双击——那正好把要防的事又做了一遍。
    """
    if sys.stdout is not None:
        return
    try:
        import ctypes
        flags = 0x30 | 0x10000 | 0x40000       # 警告图标 | 置前 | 置顶
        ctypes.windll.user32.MessageBoxW(None, msg, "Hortus", flags)
    except Exception:                          # noqa: BLE001 — 提示失败不挡启动
        logger.debug("消息框弹出失败", exc_info=True)


def _report_start_failure(exc: Exception) -> None:
    """启动失败的人话版本：日志在哪、数据有没有丢、怎么救。"""
    logger.exception("启动失败")
    detail = f"详细信息见日志：{CONFIG['log_dir']}"
    _say(f"[启动失败] {exc}\n{detail}")
    _alert(f"Hortus 启动失败：\n\n{exc}\n\n{detail}\n\n"
           "数据没有丢：backups/ 里有滚动快照，可以换回上一份正常数据。")


def _refuse_stuck(info: dict) -> None:
    """上一个实例卡着：不再起第二个，并把怎么收回现场说清楚。"""
    pid = int(info.get("pid") or 0)
    _say(f"[单实例] 上一个实例还开着但没响应（进程 {pid}），不再起第二个")
    _alert(f"Hortus 上一次的窗口还开着，但没有响应（进程 {pid}）。\n\n"
           "它可能已经卡死。请先在任务管理器里结束它，再重新打开。\n\n"
           "如果任务管理器里已经没有这个进程了，可以用命令行加 --force 启动。")


def guard_instance(args) -> int | None:
    """第一道闸：已经开着了就亮窗，卡着就拦下。返回退出码，None 表示继续启动。"""
    return instance_gate.guard(args, instance_gate.Hooks(
        acquire=acquire_lock, release=release_lock,
        running=find_running, stuck=find_stuck,
        reopen=reopen_existing, refuse=_refuse_stuck,
        say=_say, alert=_alert))


def reopen_existing(info: dict) -> None:
    """第二次启动时把已有实例重新亮出来。

    native 的窗口是进程内的：能叫回前台就叫回，叫不回来才提示用户自己切。
    Edge 路径再开一个应用窗口就行（同一服务，数据仍在同一个进程里）。
    """
    if info.get("mode") == "native":
        woken = wake_window(int(info.get("pid") or 0), CONFIG["window"]["title"])
        _say("[单实例] 原生窗口已经开着，已切回原窗口" if woken
             else "[单实例] 原生窗口已经开着，请切回那个窗口")
        return
    if open_app_window(info["url"]) is None:
        webbrowser.open(info["url"])


def _snapshot_data_repo() -> None:
    """data/ 独立仓库的每日快照，后台跑：慢、失败都不该挡开窗（见 data_version）。"""
    threading.Thread(target=data_version.snapshot_daily, name="data-snapshot",
                     daemon=True).start()


def main(argv: list[str] | None = None) -> int:
    """唯一入口：把所有「启动期异常」翻译成一句人话，再决定怎么退出。

    为什么必须包这一层：双击快捷方式走的是 pythonw，没有控制台也没有 except，
    `build()` / `store.load()` 一旦抛（garden.json 损坏、目录不可写、端口被占），
    进程就无声消失——用户看到的是「双击没反应」，然后反复双击。这里至少留下
    日志 + 消息框，并告诉用户 backups/ 里有快照可恢复。
    """
    try:
        return _launch(argv)
    except Exception as exc:                    # noqa: BLE001 - 启动期没有更上层可接
        _report_start_failure(exc)
        return 1


def _shell_mode(args) -> str:
    """把互斥的界面参数收成一个模式名，避免 _launch 里堆一串分支。

    优先级：显式原生（--native/--window）> 实验 pywebview > Edge 应用窗口
    > 普通浏览器 > 只起服务；一个都没给时回到默认的原生窗口。
    """
    if args.native or args.window:
        return "native"
    if args.pywebview:
        return "pywebview"
    if args.app:
        return "app"
    if args.browser:
        return "browser"
    if args.no_open:
        return "serve"
    return "native"


def _launch(argv: list[str] | None) -> int:
    args = parse_args(argv)
    setup_logging(CONFIG["log_level"], CONFIG["log_dir"])
    ensure_dirs()

    if not args.headless:
        code = guard_instance(args)
        if code is not None:
            return code

    container = build()
    if container.imported:
        _say("[导入] 首次运行，已从旧数据导入副本（原数据未动）")

    if args.headless:
        return run_headless(container)
    _snapshot_data_repo()
    warm_contents(container.store, after=container.search_service.prewarm)
    mode = _shell_mode(args)
    if mode == "native":
        return serve_native(container)
    if mode == "pywebview":
        return serve_window(container, args.debug)
    return serve(container, open_browser=not args.no_open, app_mode=mode == "app")


if __name__ == "__main__":
    sys.exit(main())
