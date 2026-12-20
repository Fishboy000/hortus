"""互联同步的 HTTP 传输层：纯 stdlib，不碰业务数据，不反向依赖 services。

  - 服务端：SyncHTTPServer 三个路由，全部要求 X-Hortus-Code 配对码；
    backend 由 SyncService 注入（info / export_snapshot / apply_snapshot / record_peer）。
  - 客户端：http_request 从 Python 侧发请求（手机端绕开 WebView CSP/CORS）。
"""

from __future__ import annotations

import gzip
import hmac
import json
import logging
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from app.errors import AppError, invalid_arg

logger = logging.getLogger(__name__)

SYNC_PATH = "/hortus-sync"
DEFAULT_PORT = 8787
PORT_TRIES = 10
MAX_BODY = 64 * 1024 * 1024
CODE_HEADER = "X-Hortus-Code"
DEVICE_HEADER = "X-Hortus-Device"
REV_HEADER = "X-Hortus-Rev"
BASE_REV_HEADER = "X-Hortus-Base-Rev"


def parse_address(raw: str, default_port: int = DEFAULT_PORT) -> tuple[str, int]:
    """接受 `192.168.1.5`、`192.168.1.5:8787` 或带 http:// 的写法。"""
    text = str(raw or "").strip()
    if not text:
        raise invalid_arg("请填写对方的地址（例如 192.168.1.5:8787）")
    if "://" not in text:
        text = "http://" + text
    parsed = urlparse(text)
    host = (parsed.hostname or "").strip()
    if not host:
        raise invalid_arg("地址格式不对，应为「IP:端口」，例如 192.168.1.5:8787")
    try:
        port = int(parsed.port or default_port)
    except ValueError as exc:
        raise invalid_arg("端口不是数字") from exc
    if not 1 <= port <= 65535:
        raise invalid_arg("端口超出范围")
    return host, port


def peer_unchanged(address: str, code: str, device_id: str, last_rev: str, local_rev) -> bool:
    """自动同步的轻量预检：对端 ping 返回的修订号与本机都等于上次同步后的修订号 → 跳过整包。"""
    last = str(last_rev or "")
    addr = str(address or "")
    secret = str(code or "").strip()
    if not last or not addr or not secret:
        return False
    host, port = parse_address(addr)
    ping = http_request(f"http://{host}:{port}{SYNC_PATH}/ping", secret, str(device_id or ""),
                        opts={"timeout": 8})
    return str(ping.get("rev") or "") == last and local_rev() == last


def local_ips() -> list[str]:
    """本机局域网 IPv4（去掉 127.*）：供设置页展示「本机地址」。"""
    ips: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(str(info[4][0]))
    except OSError:
        pass
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.settimeout(0.2)
            probe.connect(("10.255.255.255", 1))      # 不发包：只借路由表拿出口网卡地址
            ips.add(str(probe.getsockname()[0]))
        finally:
            probe.close()
    except OSError:
        pass
    return sorted(ip for ip in ips if ip and not ip.startswith("127."))


class SyncHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 32


class _Handler(BaseHTTPRequestHandler):
    server_version = "HortusSync/1"

    def log_message(self, fmt, *args):
        logger.debug("sync http: " + fmt, *args)

    @property
    def svc(self):
        return self.server.service              # type: ignore[attr-defined]

    def _send(self, status: int, payload: dict | bytes, gz: bool = False,
              extra_headers: dict | None = None) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8") if isinstance(payload, dict) else payload
        if gz:
            raw = gzip.compress(raw, compresslevel=5)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if gz:
            self.send_header("Content-Encoding", "gzip")
        for key, value in (extra_headers or {}).items():
            self.send_header(key, str(value))
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _auth(self) -> bool:
        given = (self.headers.get(CODE_HEADER) or "").strip()
        if hmac.compare_digest(given, self.svc.code):
            return True
        time.sleep(0.25)                          # 拖慢本机局域网内的配对码穷举
        self._send(401, {"ok": False, "error": "bad_code", "message": "配对码不对"})
        return False

    def do_GET(self):                              # noqa: N802 - stdlib 约定
        path = urlparse(self.path).path.rstrip("/")
        if path == SYNC_PATH + "/ping":
            if self._auth():
                self._send(200, self.svc.info())
            return
        if path == SYNC_PATH + "/snapshot" and self._auth():
            try:
                raw, rev = self.svc.export_snapshot_with_rev()
                self._send(200, raw, gz=True, extra_headers={REV_HEADER: rev})
            except AppError as exc:
                self._send(500, {"ok": False, "error": exc.code, "message": exc.message})
            return
        self._send(404, {"ok": False, "error": "not_found", "message": "未知同步接口"})

    def _read_body(self):
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            self._send(413, {"ok": False, "error": "bad_size", "message": "同步数据过大或为空"})
            return None
        raw = self.rfile.read(length)
        if (self.headers.get("Content-Encoding") or "").lower() != "gzip":
            return raw
        try:
            return gzip.decompress(raw)
        except OSError:
            self._send(400, {"ok": False, "error": "bad_gzip", "message": "同步数据解压失败"})
            return None

    def do_POST(self):                             # noqa: N802 - stdlib 约定
        path = urlparse(self.path).path.rstrip("/")
        if path != SYNC_PATH + "/apply":
            self._send(404, {"ok": False, "error": "not_found", "message": "未知同步接口"})
            return
        if not self._auth():
            return
        raw = self._read_body()
        if raw is None:
            return
        try:
            snapshot = json.loads(raw.decode("utf-8"))
            peer = (self.headers.get(DEVICE_HEADER) or "").strip()
            base_rev = (self.headers.get(BASE_REV_HEADER) or "").strip()
            result = self.svc.receive_snapshot(snapshot, peer, base_rev)
        except (ValueError, AppError) as exc:
            code = getattr(exc, "code", "bad_snapshot")
            msg = getattr(exc, "message", str(exc))
            status = 409 if code == "SYNC_STALE" else 400
            self._send(status, {"ok": False, "error": code, "message": msg})
            return
        self._send(200, {"ok": True, **result})


def start_http_server(backend, preferred_port: int):
    """在 0.0.0.0 上从 preferred_port 起顺延找空闲端口，返回 (server, thread, port)。"""
    import threading
    last_err = None
    for port in range(preferred_port, preferred_port + PORT_TRIES):
        try:
            srv = SyncHTTPServer(("0.0.0.0", port), _Handler)
        except OSError as exc:
            last_err = exc
            continue
        srv.service = backend                        # type: ignore[attr-defined]
        th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.1},
                              name="hortus-sync-http", daemon=True)
        th.start()
        return srv, th, port
    raise AppError("SYNC_PORT", f"同步端口 {preferred_port}–{preferred_port + PORT_TRIES - 1} 都被占用：{last_err}")


def stop_http_server(srv, thread) -> None:
    if srv is not None:
        srv.shutdown()
        srv.server_close()
    if thread is not None:
        thread.join(timeout=2)


def _error_info(exc: HTTPError) -> tuple[str, str]:
    try:
        body = json.loads(exc.read().decode("utf-8"))
        code = str(body.get("error") or "")
        if not code.startswith("SYNC_"):
            code = "SYNC_HTTP"
        return code, str(body.get("message") or f"对方返回 HTTP {exc.code}")
    except (ValueError, OSError):
        return "SYNC_HTTP", f"对方返回 HTTP {exc.code}"


def _request_headers(code: str, device_id: str, opts: dict, payload) -> dict:
    headers = {CODE_HEADER: code, DEVICE_HEADER: device_id}
    for key, value in (opts.get("headers") or {}).items():
        headers[key] = str(value)
    if payload is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        headers["Content-Encoding"] = "gzip"
    return headers


def _encode_payload(payload):
    if payload is None:
        return None
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return gzip.compress(raw, compresslevel=5)


def _response_data(resp, with_headers: bool):
    raw = resp.read()
    if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
        raw = gzip.decompress(raw)
    parsed = json.loads(raw.decode("utf-8"))
    if not with_headers:
        return parsed
    return parsed, {k.lower(): v for k, v in resp.headers.items()}


def _http_error(exc: HTTPError) -> AppError:
    if exc.code == 401:
        return AppError("SYNC_BAD_CODE", "配对码不对，或对方没有开启互联同步")
    code, message = _error_info(exc)
    return AppError(code, message)


def _do_request(req: Request, timeout: int, with_headers: bool):
    try:
        with urlopen(req, timeout=timeout) as resp:       # noqa: S310 - 用户指定的局域网地址
            return _response_data(resp, with_headers)
    except HTTPError as exc:
        raise _http_error(exc) from exc
    except URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise AppError("SYNC_UNREACHABLE",
                       f"连不上对方（{reason}）：确认两台设备在同一 Wi-Fi、"
                       "对方已开启互联同步，且地址端口填写正确") from exc
    except (TimeoutError, socket.timeout) as exc:
        raise AppError("SYNC_TIMEOUT", "连接对方超时：检查是否在同一局域网，或地址是否填写正确") from exc
    except OSError as exc:
        raise AppError("SYNC_UNREACHABLE", f"连接失败：{exc}") from exc


def http_request(url: str, code: str, device_id: str, payload: dict | None = None,
                 opts: dict | None = None):
    """带配对码请求一次（有 payload 即 POST，否则 GET）；opts 支持 timeout/with_headers/headers。"""
    opts = opts or {}
    headers = _request_headers(code, device_id, opts, payload)
    data = _encode_payload(payload)
    req = Request(url, data=data, method="POST" if data is not None else "GET", headers=headers)
    return _do_request(req, int(opts.get("timeout", 15)), bool(opts.get("with_headers")))
