"""安卓嵌入入口：在手机 App 的 Python 进程里起同一套本地服务。

桌面走 `main.py`（原生窗口 / Edge / 浏览器）；安卓壳（WebView + Chaquopy）
不要任何窗口分支，只要一条「不起窗口、只起服务」的启动链：

    start(home, web)  → 装配容器 → 起 WebServer → 返回页面 URL
    stop()            → 停服务 + 跑退出清理（正文快照 / 后台任务）

为什么不给 `main.py` 加参数：它顶部 import 的单实例锁 / 窗口模块是 Win32 专用的
（`ctypes.WinDLL`），安卓上一 import 就失败。本模块只在函数内部延迟 import，
也不碰单实例、托盘、内置浏览器、Edge 应用窗口这些桌面件。

桌面自测（临时目录起服务、自检一次首页 HTTP 再退出，不碰真实 data/）：

    python -m app.mobile_entry --home <临时目录> --selftest
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

_state: dict = {}

# WebView 的 localStorage 按 origin 隔离：端口随系统分配时每次启动都是新 origin，
# dg-lib-cache（首屏预加载）和其它本地偏好都读不到。手机端优先绑固定回环端口，
# 只有被占用时才退回系统随机端口（缓存本次失效，但功能不受影响）。
MOBILE_WEB_PORT = 17321


def _say(msg: str) -> None:
    """CLI 输出（同 main.py 的 _say：pythonw 下 stdout 为 None 时静默跳过）。"""
    if sys.stdout is None:
        return
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


def _apply_env(home: str, web: str = "") -> None:
    """先把路径写进环境变量；必须在 import app.config 之前（config 顶层按环境变量定路径）。"""
    root = Path(home).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    os.environ["GARDEN_HOME"] = str(root)
    # 手机端不做旧库首次迁移：指向 home 下不存在的名字，import_if_missing 自然跳过
    os.environ["GARDEN_LEGACY_DATA_DIR"] = str(root / "legacy-not-present")
    os.environ["GARDEN_DEVICE_KIND"] = "mobile"
    os.environ["GARDEN_ATTACHMENTS_DIR"] = str(root / "attachments")
    if web:
        os.environ["GARDEN_WEB_DIR"] = str(Path(web).expanduser().resolve())


def _make_server(container, hub, port: int):
    from app.config import CONFIG, WEB_DIR
    from app.platform.http_server import WebServer

    return WebServer(WEB_DIR, CONFIG["http"]["host"], port,
                     api=container.api, hub=hub,
                     attachments=container.attachment_service,
                     startpage=container.startpage_service,
                     favicons=container.favicon_service,
                     music=getattr(container, "music_service", None))


def _start_server(container, hub):
    """建 WebServer 并起线程，返回 (server, url)；手机端优先固定端口保住 localStorage。"""
    from app.config import CONFIG

    port = int(CONFIG["http"]["port"] or MOBILE_WEB_PORT)
    try:
        server = _make_server(container, hub, port)
        return server, server.start()
    except OSError:
        if not port:
            raise
        logger.warning("固定端口 %s 被占用，回退随机端口", port)
        server = _make_server(container, hub, 0)
        return server, server.start()


def _mobile_url(url: str, theme: str = "light", accent: str = "fjord") -> str:
    """首页地址带 ?host=mobile&theme=...&accent=...：boot-theme.js 首帧据此挂
    html[data-host="mobile"] 并直接定下深浅主题与主题包（不依赖 WebView 随机端口下的
    localStorage）；accent 只认三套主题包 id，其余回落 fjord。"""
    if accent not in ("fjord", "paper", "broadsheet"):
        accent = "fjord"
    query = ("host=mobile&theme=" + ("dark" if theme == "dark" else "light")
             + "&accent=" + accent)
    return url + ("&" if "?" in url else "?") + query


def start(home: str, web: str = "") -> str:
    """起手机版本地服务并返回页面地址；同一进程里重复调用返回同一地址。"""
    if _state.get("server") is not None:
        return _state["url"]
    _apply_env(home, web)
    from app.api.bridge import attach_hub
    from app.bootstrap import build
    from app.config import CONFIG, ensure_dirs
    from app.data.content_warm import warm as warm_contents
    from app.logging_setup import setup_logging
    from app.platform.ws_hub import Hub
    from app.services.settings_service import boot_accent, boot_theme

    setup_logging(CONFIG["log_level"], CONFIG["log_dir"])
    ensure_dirs()
    container = build(import_legacy=False)
    warm_contents(container.store, delay=0.2)   # 后台预热正文，避免同步快照逐篇冷读外置存储
    hub = Hub(container.api)
    attach_hub(hub)
    server, url = _start_server(container, hub)
    url = _mobile_url(url, boot_theme(container.store), boot_accent(container.store))
    _state.update(server=server, url=url, container=container)
    logger.info("手机端服务已启动：%s", url)
    return url


def stop() -> None:
    """停服务并跑退出清理（lifecycle 只能走一轮：一个进程一次生命周期）。"""
    from app.platform import lifecycle

    server = _state.pop("server", None)
    if server is not None:
        server.stop()
    _state.clear()
    lifecycle.on_shutdown()


def _http_probe(url: str) -> int:
    """GET 一次首页并读掉一点正文，返回 HTTP 状态码（自检用，只打本机回环）。"""
    from urllib.request import urlopen

    with urlopen(url, timeout=15) as resp:  # noqa: S310 - 本机 127.0.0.1
        resp.read(64)
        return resp.status


def _api_probe(url: str) -> bool:
    """POST 一次只读接口（nodes_get_tree），信封 ok=true 即算后端链路通。"""
    import json
    from urllib.request import Request, urlopen

    base = url.rsplit("/", 1)[0]
    req = Request(base + "/api/nodes_get_tree", data=b"{}", method="POST",
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=15) as resp:      # noqa: S310 - 本机 127.0.0.1
        payload = json.loads(resp.read().decode("utf-8"))
    return bool(payload.get("ok"))


def selftest(home: str, web: str = "") -> int:
    """起服务 → 打一枪首页 / 一条只读接口 → 停掉；全通过返回 0。"""
    url = start(home, web)
    try:
        status = _http_probe(url)
        api_ok = _api_probe(url)
    finally:
        stop()
    ok = status == 200 and api_ok
    _say(("[手机端] 自检通过 " + url) if ok
         else "[手机端] 自检失败：首页 HTTP %s，接口 ok=%s" % (status, api_ok))
    return 0 if ok else 1


def _wait_forever() -> None:
    gate = threading.Event()
    try:
        while not gate.is_set():
            gate.wait(0.5)
    except KeyboardInterrupt:
        _say("[手机端] 收到中断信号")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Hortus 安卓嵌入入口（桌面自测用）")
    ap.add_argument("--home", required=True, help="可写根目录（GARDEN_HOME）")
    ap.add_argument("--web", default="", help="前端静态目录（默认用仓库内 web/）")
    ap.add_argument("--selftest", action="store_true", help="起服务自检一次后退出")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest(args.home, args.web)
    url = start(args.home, args.web)
    _say("[手机端] " + url)
    try:
        _wait_forever()
    finally:
        stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())