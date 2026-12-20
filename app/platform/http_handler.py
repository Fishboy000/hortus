"""HTTP 请求处理器：静态资源 + 极薄的 /api 分派 + WebSocket 升级。

从 http_server.py 拆出（加完入口校验后越过 300 行红线）。服务生命周期仍留在
http_server.py 的 WebServer；这里只认「一条请求怎么处理」。

安全边界：没有账号鉴权（单用户本机应用），但 Host 必须是回环名、写请求的
Origin / Sec-Fetch-Site 必须同站、/api 只收 JSON。判断逻辑在 http_guard.py。
"""

from __future__ import annotations

import json
import logging
from http.server import SimpleHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

from app.platform.http_clientlog import CLIENT_LOG_PATH, receive_client_log
from app.platform.http_agent import AGENT_PREFIX, serve_agent
from app.platform.http_covers import receive_cover
from app.platform.http_files import serve_attachment
from app.platform.http_guard import (content_security_policy, cross_site,
                                     local_host, local_origin)
from app.platform.http_icons import ICON_PREFIX, serve_icon
try:                                    # 音乐扩展可整块摘掉：GET /music/ 自然 404
    from app.platform.http_music import MUSIC_PREFIX, serve_music
except ImportError:
    MUSIC_PREFIX = None
    serve_music = None
from app.platform.http_preview import PREVIEW_PATH, serve_preview
from app.platform.http_static import prepare_static
from app.platform.http_upload import UPLOAD_ATTACH_PATH, receive_upload
from app.platform.http_wallpaper import (UPLOAD_WALLPAPER_PATH, WALLPAPER_PREFIX,
                                        receive_wallpaper_upload, serve_wallpaper)
from app.platform.http_login_wallpaper import (UPLOAD_LOGIN_WALLPAPER_PATH,
                                              receive_login_wallpaper_upload)
from app.platform.ws_protocol import (HANDSHAKE_OK, WsConnection, accept_key,
                                      is_upgrade)

logger = logging.getLogger(__name__)

# 窗口存活判定（为什么不用「盯浏览器进程」见 http_server.WebServer.watch_liveness）
ALIVE_PATH = "/__alive"        # 页面每几秒打一次
BYE_PATH = "/__bye"            # 关窗/刷新前用 sendBeacon 打一次

# Windows 注册表可能把 .js 映射成 text/plain，这里强制纠正，避免脚本被浏览器拒绝。
MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".woff2": "font/woff2",
    ".ico": "image/x-icon",
}

API_PREFIX = "/api/"
ATTACH_PREFIX = "/attachment/"


class Handler(SimpleHTTPRequestHandler):
    """静态文件 + /api + /ws 的请求处理器，由 WebServer.start 绑定 api 后实例化。"""

    api = None
    protocol_version = "HTTP/1.1"
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, **MIME}
    _app_document = False

    def end_headers(self) -> None:
        # 接口默认 no-store；静态资源由 http_static 登记 no-cache + ETag
        # （每次校验、改完刷新即生效）；附件由 http_files 显式登记可缓存策略
        # ——否则缩略图滚出视图被回收后会重新下载。
        self.send_header("Cache-Control", getattr(self, "_cache_control", None) or "no-store")
        self._cache_control = None
        etag = getattr(self, "_etag", None)
        if etag:
            self.send_header("ETag", etag)
        self._etag = None
        # 静态资源登记过 Range：不带这个头，Chromium 会把 <video> 判成「不可 seek」
        # （seekable=[0,0]，currentTime 赋值静默失败）。见 http_static.send_range 的说明。
        if getattr(self, "_accept_ranges", False):
            self.send_header("Accept-Ranges", "bytes")
        self._accept_ranges = False
        # 显式声明连接关闭，避免 WebView2 下 keep-alive 连接复用卡死
        # （33 个静态资源在并发连接数附近断崖式停住的根因）
        if self.close_connection:
            self.send_header("Connection", "close")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        # CSP 只发给主文档：预览页与起始页有内联启动脚本，套上会白屏。
        if self._app_document:
            host = (self.headers.get("Host") or "").strip()
            self.send_header("Content-Security-Policy", content_security_policy(host))
        self._app_document = False
        super().end_headers()

    def _forbid(self, reason: str) -> None:
        logger.warning("拒绝了 %s 的请求：%s", self.path, reason)
        # 状态行按 latin-1 编码，中文原因写进去会抛 UnicodeEncodeError、连接直接断掉。
        self.send_error(403, "forbidden")

    def log_message(self, fmt: str, *args) -> None:
        logger.debug("http %s - %s", self.address_string(), fmt % args)

    def do_GET(self) -> None:                        # noqa: N802 - 继承自标准库
        if not local_host(self.headers):
            self._forbid("Host 不是回环地址")
            return
        if is_upgrade(self.headers):
            self._upgrade_ws()
            return
        # 静态资源每个响应后关闭连接：WebView2 对同源开 6 条并发连接，
        # keep-alive 复用时存在时序竞态，导致连接占满后新请求进不来。
        # 关连接换新建连接；未改动的资源只回 304 头部，开销可忽略。
        self.close_connection = True
        path = urlparse(self.path).path
        self._app_document = path in ("/", "/index.html")
        if path == PREVIEW_PATH:
            # Markdown 预览：/preview?p=<绝对路径>，实现与安全边界见 platform/http_preview.py
            serve_preview(self, parse_qs(urlparse(self.path).query))
            return
        if path.startswith(ATTACH_PREFIX):
            serve_attachment(self, path, ATTACH_PREFIX)   # 实现见 platform/http_files.py
            return
        if path.startswith(WALLPAPER_PREFIX):
            serve_wallpaper(self, path, WALLPAPER_PREFIX)  # 实现见 platform/http_wallpaper.py
            return
        if path.startswith(ICON_PREFIX):
            serve_icon(self, path, ICON_PREFIX)            # 实现见 platform/http_icons.py
            return
        if MUSIC_PREFIX and serve_music and path.startswith(MUSIC_PREFIX):
            serve_music(self, path)                         # 本地音乐流，见 platform/http_music.py
            return
        if prepare_static(self, path):                     # ETag/304，见 http_static.py
            return
        super().do_GET()

    def _upgrade_ws(self) -> None:
        """把这条连接升级成 WebSocket，交给 hub 在当前线程里跑读循环。

        写用 self.connection.sendall（BaseHTTPRequestHandler 的 wfile 不缓冲，
        但 sendall 能保证一次写出完整握手）；读继续用 self.rfile —— 它可能已经
        缓冲了握手之后的字节，另开 socket 读会把这段数据丢掉。
        """
        if not local_origin(self.headers):
            self._forbid("WebSocket 只接受本机页面（Origin 非回环）")
            return
        hub = getattr(self.server, "hub", None)
        if hub is None:
            self.send_error(501, "websocket not enabled")
            return
        key = self.headers.get("Sec-WebSocket-Key") or ""
        if not key:
            self.send_error(400, "missing Sec-WebSocket-Key")
            return
        self.connection.sendall(HANDSHAKE_OK.format(key=accept_key(key)).encode("ascii"))
        self.close_connection = True
        hub.serve(WsConnection(self.connection, self.rfile))

    def do_POST(self) -> None:                       # noqa: N802 - 继承自标准库
        if not self._write_allowed():
            return
        path = urlparse(self.path).path
        if path.startswith(AGENT_PREFIX):
            serve_agent(self)                        # 外部 agent：多一道口令，见 http_agent.py
            return
        if path == UPLOAD_WALLPAPER_PATH:
            receive_wallpaper_upload(self)
            return
        if path == UPLOAD_LOGIN_WALLPAPER_PATH:
            receive_login_wallpaper_upload(self)
            return
        if self._route_side_channel(path):
            return
        if not path.startswith(API_PREFIX):
            self.send_error(404, "unknown endpoint")
            return
        self._serve_api(path[len(API_PREFIX):])

    def _write_allowed(self) -> bool:
        """写请求的本机边界：Host 与跨站标记。"""
        if not local_host(self.headers):
            self._forbid("Host 不是回环地址")
            return False
        # 别的网页可以发 form/text 请求到 127.0.0.1，不能让它替用户触发删除、
        # 清空回收站或关窗。
        if cross_site(self.headers) or not local_origin(self.headers):
            self._forbid("跨站写请求")
            return False
        return True

    def _serve_api(self, name: str) -> None:
        """读 JSON 报文、调 Api.invoke、回信封。"""
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self._send_json({"ok": False, "error": {
                "code": "BAD_REQUEST", "message": "接口请求必须使用 application/json"}}, 415)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            params = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(params, dict):
                params = {}
            payload = self.api.invoke(name, params)
        except Exception as exc:                     # noqa: BLE001 - 兜底转信封
            logger.exception("接口调用失败：%s", name)
            payload = {"ok": False,
                       "error": {"code": "BAD_REQUEST", "message": str(exc)}}
        self._send_json(payload)

    def _route_side_channel(self, path: str) -> bool:
        """心跳/关闭、上传都不走 /api；处理掉返回 True。"""
        if path in (ALIVE_PATH, BYE_PATH):
            self._consume_body()
            live = getattr(self.server, "liveness", None)
            if live is not None:
                live.mark_alive() if path == ALIVE_PATH else live.mark_bye()
            self._send_json({"ok": True})
            return True
        if path == CLIENT_LOG_PATH:
            receive_client_log(self)      # 实现见 platform/http_clientlog.py
            return True
        if path == UPLOAD_ATTACH_PATH:
            receive_upload(self)          # 实现见 platform/http_upload.py
            return True
        # 视频封面回传：POST /attachment/<id>/cover?w=96（前端抽到的那一帧 JPEG）
        if path.startswith(ATTACH_PREFIX) and receive_cover(self, path, ATTACH_PREFIX):
            return True
        return False

    def _consume_body(self) -> None:
        """心跳报文没有内容，也必须读掉，否则连接会卡在半包上。"""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > 0:                  # 负数会让 read(-1) 读到 EOF，把线程挂死
            self.rfile.read(length)

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            # 客户端已经走了（拖到一半关窗、松手前切页）。响应写不出去不是应用故障，
            # 但 stdlib 会把整段 traceback 打到 stderr，看着像服务崩了。
            self.close_connection = True
