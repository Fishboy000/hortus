"""诊断：WebView2 加载本项目页面时，静态资源为何在第 7～8 个就停住。

背景（已确认的事实）：
    - 后端接口正常：普通 HTTP 客户端把 33 个静态资源全拉一遍，全部 200；
      nodes_stats 返回 701 节点 / 503 正文 / 50.9 万字。
    - 只有 WebView2（pywebview 的 edgechromium 后端）会中途停：
      首页到了，之后 css 拉了 7 个左右，js 一个都没到，页面只剩背景色。
    - 之前几次 A/B 同时换了多个变量（基类、服务器类、allow_reuse_address…），
      归因不成立；而且同一个裸 socket 实现，probe15 全通、probe17 只到 8 个，
      说明存在时序 flakiness。

本探针的设计原则：一次只动一个变量，且同一配置跑两遍（看是否 flaky）。

变量表：
    server   = simple | threaded
        simple  : http.server.ThreadingHTTPServer（现状）
        threaded: socketserver.ThreadingTCPServer + ThreadingMixIn，手工建
    handler  = std | own
        std     : SimpleHTTPRequestHandler（现状）
        own     : 自己写 do_GET（探针 19 里全通的那个版本）
    backlog  = 5 | 128
    proto    = HTTP/1.0 | HTTP/1.1

用法： python tools/_diag_static.py <server> <handler> <backlog> <proto>
"""

from __future__ import annotations

import functools
import http.server
import socket
import socketserver
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"

SERVER = sys.argv[1] if len(sys.argv) > 1 else "simple"
HANDLER = sys.argv[2] if len(sys.argv) > 2 else "std"
BACKLOG = int(sys.argv[3]) if len(sys.argv) > 3 else 5
PROTO = sys.argv[4] if len(sys.argv) > 4 else "http10"

_KEY = f"{SERVER}-{HANDLER}-{BACKLOG}-{PROTO}"
PORT = 18900 + (sum(ord(c) * (i + 1) for i, c in enumerate(_KEY)) % 400)
T0 = time.time()
HITS: list[tuple[float, str]] = []

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}


class OwnHandler(http.server.BaseHTTPRequestHandler):
    """探针 19 里 33/33 全通的那个实现，原样搬过来当对照组。"""

    protocol_version = "HTTP/1.1"

    def do_GET(self):                        # noqa: N802
        rel = self.path.split("?")[0]
        if rel == "/":
            rel = "/index.html"
        path = (WEB / rel.lstrip("/")).resolve()
        try:
            path.relative_to(WEB.resolve())
        except ValueError:
            self.send_error(403)
            return
        if not path.is_file():
            self.send_error(404)
            return
        data = path.read_bytes()
        HITS.append((time.time() - T0, rel))
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(path.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class StdHandler(SimpleHTTPRequestHandler):
    """现状实现，只加一个计数钩子，不改任何行为。"""

    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, **MIME}

    def do_GET(self):                        # noqa: N802
        HITS.append((time.time() - T0, self.path))
        return super().do_GET()

    def log_message(self, *a):
        pass


class ThreadedServer(socketserver.ThreadingTCPServer):
    request_queue_size = 5
    allow_reuse_address = True
    daemon_threads = True


def build_server():
    handler = StdHandler if HANDLER == "std" else OwnHandler
    if PROTO == "http11":
        handler.protocol_version = "HTTP/1.1"

    if SERVER == "simple":
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler)
        srv.daemon_threads = True
    else:
        srv = ThreadedServer(("127.0.0.1", PORT), handler)
        srv.request_queue_size = BACKLOG
    return srv


def main() -> int:
    import webview

    srv = build_server()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    time.sleep(0.4)

    url = f"http://127.0.0.1:{PORT}/index.html"
    print(f"=== server={SERVER} handler={HANDLER} backlog={BACKLOG} "
          f"proto={PROTO} port={PORT} ===", flush=True)

    window = webview.create_window("diag", url, frameless=True, easy_drag=False,
                                   width=900, height=600, background_color="#F6F6F4")

    def after():
        time.sleep(14.0)
        css = [h for _, h in HITS if h.endswith(".css")]
        js = [h for _, h in HITS if h.endswith(".js")]
        print(f"--- css {len(css)}/14  js {len(js)}/18  total {len(HITS)} ---", flush=True)
        for t, h in HITS:
            print(f"    {t:6.2f}s  {h}", flush=True)
        try:
            window.destroy()
        except Exception:
            pass

    threading.Thread(target=after, daemon=True).start()
    webview.start(private_mode=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
