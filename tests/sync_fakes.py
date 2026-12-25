"""云端同步测试用的本地 WebDAV 替身（纯 stdlib）：映射到临时目录，随机端口。

支持云端同步用到的五个方法：PROPFIND(Depth:1) / GET / PUT / MKCOL / DELETE；
可选 Basic 鉴权、按方法注入 503 失败（验重试）。测试与手动调试共用——
等真实网盘可用后换地址即可，客户端代码零改动。
"""

from __future__ import annotations

import base64
import shutil
import tempfile
import threading
import urllib.parse
import xml.sax.saxutils as saxutils
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DAV_PREFIX = "/dav"
DAV_NS = "DAV:"


class LocalDavServer:
    def __init__(self, root: str | Path | None = None, username: str = "", password: str = ""):
        self.root = Path(root) if root else Path(tempfile.mkdtemp(prefix="hortus_dav_"))
        self.root.mkdir(parents=True, exist_ok=True)
        self._owns_root = root is None
        self.username = username or ""
        self.password = password or ""
        self.failures: dict[str, int] = {}       # 方法名 → 剩余返回 503 的次数
        self.truncate_gets = 0                   # 剩余模拟 GET 响应被截断的次数
        self.log: list[tuple[str, str, int]] = []
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        port = self._httpd.server_address[1] if self._httpd else 0
        return f"http://127.0.0.1:{port}{DAV_PREFIX}/"

    def start(self) -> str:
        outer = self

        class Handler(_DavHandler):
            server_ref = outer

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.url

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        if self._owns_root and self.root.is_dir():
            shutil.rmtree(self.root, ignore_errors=True)

    def __enter__(self) -> "LocalDavServer":
        self.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.stop()


class _DavHandler(BaseHTTPRequestHandler):
    server_ref: LocalDavServer
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):        # 静默：不往测试输出里刷访问日志
        pass

    # ---- 方法入口 ----
    def do_PROPFIND(self):
        self._handle("PROPFIND")

    def do_GET(self):
        self._handle("GET")

    def do_PUT(self):
        self._handle("PUT")

    def do_MKCOL(self):
        self._handle("MKCOL")

    def do_DELETE(self):
        self._handle("DELETE")

    # ---- 公共分发 ----
    def _handle(self, method: str) -> None:
        dav = self.server_ref
        if not self._authorized():
            self._send(401, b"", {"WWW-Authenticate": 'Basic realm="hortus-dav"'}, method)
            return
        left = dav.failures.get(method, 0)
        if left > 0:
            dav.failures[method] = left - 1
            self._send(503, b"", {}, method)
            return
        target = self._target()
        if target is None:
            self._send(403, b"", {}, method)
            return
        handler = {"PROPFIND": self._propfind, "GET": self._get, "PUT": self._put,
                   "MKCOL": self._mkcol, "DELETE": self._delete}[method]
        handler(target, method)

    def _authorized(self) -> bool:
        dav = self.server_ref
        if not dav.username and not dav.password:
            return True
        expected = "Basic " + base64.b64encode(f"{dav.username}:{dav.password}".encode("utf-8")).decode("ascii")
        return self.headers.get("Authorization") == expected

    def _target(self) -> Path | None:
        raw = urllib.parse.urlsplit(self.path).path
        decoded = urllib.parse.unquote(raw)
        if not (decoded == DAV_PREFIX or decoded.startswith(DAV_PREFIX + "/")):
            return None
        rel = decoded[len(DAV_PREFIX):].strip("/")
        root = self.server_ref.root.resolve()
        target = (root / rel).resolve() if rel else root
        if target != root and root not in target.parents:
            return None
        return target

    # ---- 各方法 ----
    def _propfind(self, target: Path, method: str) -> None:
        if not target.exists():
            self._send(_missing_status(target), b"", {}, method)
            return
        root = self.server_ref.root.resolve()
        items = [target]
        if target.is_dir() and (self.headers.get("Depth") or "1") != "0":
            items.extend(sorted(target.iterdir(), key=lambda p: p.name))
        parts = []
        for item in items:
            rel = item.relative_to(root).as_posix()
            href = DAV_PREFIX + "/" + (rel if rel != "." else "")
            if item.is_dir() and not href.endswith("/"):
                href += "/"
            href = urllib.parse.quote(href, safe="/")
            if item.is_dir():
                prop = "<d:resourcetype><d:collection/></d:resourcetype>"
            else:
                prop = f"<d:resourcetype/><d:getcontentlength>{item.stat().st_size}</d:getcontentlength>"
            parts.append(
                "<d:response><d:href>" + saxutils.escape(href) + "</d:href>"
                "<d:propstat><d:prop>" + prop + "</d:prop>"
                "<d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>"
            )
        xml = ('<?xml version="1.0" encoding="utf-8"?><d:multistatus xmlns:d="DAV:">'
               + "".join(parts) + "</d:multistatus>").encode("utf-8")
        self._send(207, xml, {"Content-Type": "application/xml; charset=utf-8"}, method)

    def _get(self, target: Path, method: str) -> None:
        if not target.is_file():
            self._send(_missing_status(target), b"", {}, method)
            return
        data = target.read_bytes()
        dav = self.server_ref
        if dav.truncate_gets > 0:
            dav.truncate_gets -= 1
            dav.log.append((method, self.path, 200))
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data[:max(0, len(data) // 2)])
            self.wfile.flush()
            self.close_connection = True
            return
        self._send(200, data, {"Content-Type": "application/octet-stream"}, method)

    def _put(self, target: Path, method: str) -> None:
        if not target.parent.is_dir():
            self._send(409, b"", {}, method)
            return
        length = int(self.headers.get("Content-Length") or 0)
        data = self.rfile.read(length) if length > 0 else b""
        existed = target.is_file()
        target.write_bytes(data)
        self._send(204 if existed else 201, b"", {}, method)

    def _mkcol(self, target: Path, method: str) -> None:
        if target.exists():
            self._send(405, b"", {}, method)
            return
        if not target.parent.is_dir():
            self._send(409, b"", {}, method)
            return
        target.mkdir()
        self._send(201, b"", {}, method)

    def _delete(self, target: Path, method: str) -> None:
        if not target.exists():
            self._send(_missing_status(target), b"", {}, method)
            return
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        self._send(204, b"", {}, method)

    # ---- 响应 ----
    def _send(self, status: int, body: bytes, headers: dict, method: str) -> None:
        # 先记账再回包：客户端拿到响应立刻断言日志时，不会因处理线程还没 append 而漏记。
        self.server_ref.log.append((method, self.path, status))
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body and method != "HEAD":
            self.wfile.write(body)


def _missing_status(target: Path) -> int:
    """父目录存在返回 404；父目录也不存在返回 409（模拟坚果云 WebDAV 行为）。"""
    return 404 if target.parent.is_dir() else 409