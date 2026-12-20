"""本地服务：静态资源 + /api 传输，stdlib 实现，只绑回环地址。

历史背景（务必保留，别再走回头路）：
    本项目最初用 pywebview 开桌面窗口、用 js_api 做桥接。实测在开发机上
    WebView2 内核始终无法初始化（`CoreWebView2` 为 None → 窗口内容区空白、
    evaluate_js 返回 None 或永久阻塞）。一行 `<h1>hello</h1>` 的内联窗口
    同样空白，证明与业务代码、与本项目页面无关，是壳层本身不可用。

    因此传输层改为「本地 HTTP + 系统浏览器」：
      - 前端组件逻辑不变（bridge.js 自动探测 pywebview 是否存在）
      - 没有 WebView2 依赖，不受其版本/状态影响
      - 不再需要处理 file:// 的 CORS 限制

    将来若恢复独立窗口，只需让窗口加载同一个 http 地址，后端前端均无需改动。

请求处理（静态、/api、/ws、/attachment）在 http_handler.py；入口校验在
http_guard.py。这里只剩服务生命周期与窗口存活判定。
"""

from __future__ import annotations

import functools
import logging
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Callable

from app.platform.http_handler import Handler
from app.platform.http_ports import bind_safe
from app.platform import agent_token

logger = logging.getLogger(__name__)

# 窗口存活判定（为什么不用「盯浏览器进程」见 watch_liveness 的注释）
ALIVE_TIMEOUT = 90.0           # 心跳断了多久认定窗口没了（窗口最小化时浏览器会限流定时器）
BYE_GRACE = 2.5                # 收到 bye 后再等一会儿，刷新会在几秒内重新打心跳，从而取消退出


class _Server(ThreadingHTTPServer):
    """本地服务：把 listen backlog 从 stdlib 默认的 5 抬到 128。

    为什么必须改：Chromium 对同一 origin 一次开满 6 条连接，而 ``TCPServer``
    的 ``request_queue_size`` 默认是 5——第 6 条 SYN 落在 backlog 之外会被拒绝，
    浏览器那边就是一个静态资源静默 404/失败。本机稳定复现为「index.html 里
    第 6 个 <link> 永远加载不到」（sidebar-foot.css），侧栏底部按钮区因此整套
    样式裸奔。所以这个值要在 **bind/listen 之前**生效，只能靠子类类属性，
    构造完再赋值没用。
    """

    daemon_threads = True
    request_queue_size = 128


class WebServer:
    """一条线程跑 serve_forever，主线程负责打开浏览器与等待退出。"""

    def __init__(self, directory: Path | str, host: str = "127.0.0.1",
                 port: int = 0, api=None, **extra):
        self.directory = str(Path(directory).resolve())
        self.host = host
        self.port = port
        self.api = api
        # extra 装可选配件：hub（ws 连接池）/ attachments（附件服务）。
        # 用 **extra 而不是逐个形参：形参含 self 已占 1 个，逐个加会撞「参数 > 5」红线。
        self.hub = extra.get("hub")                    # 没有 hub 时 /ws 升级会被拒
        self.attachments = extra.get("attachments")    # 没有则 /attachment 全 404
        self.startpage = extra.get("startpage")        # 没有则 /wallpaper 全 404
        self.favicons = extra.get("favicons")          # 没有则 /icon 全 404
        self.music = extra.get("music")                # 没有则 /music 全 404
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._last_alive = 0.0
        self._bye_at = 0.0
        self._ever_alive = False

    def _bind(self, handler):
        """绑监听端口；系统分到浏览器封禁端口就换一个（见 http_ports.bind_safe）。"""
        return bind_safe(_Server, self.host, self.port, handler)

    def start(self) -> str:
        """启动并返回可直接打开的 URL。"""
        # 启动即发口令：外部工具第一次调用时文件已经在，不用先"随便打一次接口"。
        agent_token.ensure()
        handler_cls = type("BoundHandler", (Handler,), {"api": self.api})
        handler = functools.partial(handler_cls, directory=self.directory)
        self._server = self._bind(handler)
        self._server.daemon_threads = True
        self._server.liveness = self                      # 让 Handler 能回报心跳
        self._server.hub = self.hub                       # 让 /ws 升级能找到连接池
        self._server.attachments = self.attachments       # 让 /attachment 能找附件
        self._server.startpage = self.startpage           # 让 /wallpaper 能找壁纸
        self._server.favicons = self.favicons             # 让 /icon 能找图标缓存
        self._server.music = self.music                   # 让 /music 能找音乐服务
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(
            target=self._server.serve_forever, name="garden-http", daemon=True)
        self._thread.start()
        url = f"http://{self.host}:{self.port}/index.html"
        logger.info("前端服务已启动：%s", url)
        return url

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        logger.info("前端服务已停止")

    @property
    def running(self) -> bool:
        return self._server is not None

    # -- 窗口存活 ---------------------------------------------------------
    def mark_alive(self) -> None:
        self._last_alive = time.monotonic()
        if not self._ever_alive:
            self._ever_alive = True
            logger.info("界面已连上（开始判定窗口存活）")
        self._bye_at = 0.0                                # 收到心跳就撤销待定的退出

    def mark_bye(self) -> None:
        self._bye_at = time.monotonic()
        logger.info("界面发出关闭信号，%.1f 秒内没有新心跳就退出", BYE_GRACE)

    def watch_liveness(self, on_gone: Callable[[str], None], tick: float = 0.5) -> threading.Thread:
        """按页面的心跳判断界面还在不在。

        为什么不再盯 Edge 进程：`--app` 窗口的进程会在启动后几秒把活交给别的进程、
        或者常驻不退，进程死活和窗口存亡没有对应关系。实测关窗后两个实例各占一个
        端口继续跑（5350 / 6269），就是盯进程猜错的后果。页面自己报活才可靠。
        """
        def loop() -> None:
            while True:
                time.sleep(tick)
                now = time.monotonic()
                if self._bye_at and now - self._bye_at >= BYE_GRACE:
                    on_gone("界面已关闭")
                    return
                if self._ever_alive and now - self._last_alive >= ALIVE_TIMEOUT:
                    on_gone(f"界面超过 {int(ALIVE_TIMEOUT)} 秒没有心跳")
                    return

        thread = threading.Thread(target=loop, name="garden-liveness", daemon=True)
        thread.start()
        return thread
