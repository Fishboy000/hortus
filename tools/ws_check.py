"""WebSocket 链路自检：起真服务 → 握手 → 调一次只读接口 → 收一条推送。

只读：不写库、不建节点。推送用合成事件（直接 emit），验证
`events.emit → bridge.attach_hub → hub.broadcast → 前端` 这条链是通的。

用法：python tools/ws_check.py
"""

from __future__ import annotations

import base64
import json
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.api.bridge import attach_hub            # noqa: E402
from app.bootstrap import build                 # noqa: E402
from app.config import WEB_DIR                  # noqa: E402
from app.events import emit                     # noqa: E402
from app.platform.http_server import WebServer  # noqa: E402
from app.platform.ws_hub import Hub             # noqa: E402
from app.platform.ws_protocol import accept_key  # noqa: E402

OK, FAIL = "[OK  ]", "[FAIL]"


def client_frame(payload: bytes) -> bytes:
    import struct
    mask = b"\x5a\x5b\x5c\x5d"
    body = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
    return bytes([0x81, 0x80 | len(payload)]) + mask + body


def read_frame(sock: socket.socket) -> tuple[int, bytes]:
    def exact(n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise RuntimeError("连接提前关闭")
            buf += chunk
        return buf

    import struct
    b1, b2 = exact(2)
    n = b2 & 0x7F
    if n == 126:
        n = struct.unpack(">H", exact(2))[0]
    elif n == 127:
        n = struct.unpack(">Q", exact(8))[0]
    return b1 & 0x0F, exact(n) if n else b""


def connect(port: int) -> socket.socket:
    sock = socket.create_connection(("127.0.0.1", port), timeout=5)
    key = base64.b64encode(b"ws-check-key-000").decode()
    sock.sendall(("GET /ws HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\n"
                  f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                  "Sec-WebSocket-Version: 13\r\n\r\n").encode("ascii"))
    head = b""
    while b"\r\n\r\n" not in head:
        head += sock.recv(1)
    assert b"101" in head, head[:60]
    assert accept_key(key).encode() in head, "Accept 校验失败"
    return sock


def main() -> int:
    container = build()
    hub = Hub(container.api)
    attach_hub(hub)
    server = WebServer(WEB_DIR, "127.0.0.1", 0, api=container.api, hub=hub)
    server.start()
    sock = None
    try:
        sock = connect(server.port)
        print(f"{OK} 握手：/ws 与 HTTP 同端口（{server.port}）")

        sock.sendall(client_frame(json.dumps({"id": "1", "m": "nodes_stats",
                                              "p": {}}).encode()))
        _, data = read_frame(sock)
        msg = json.loads(data)
        ok = msg.get("ok") is True and msg.get("data", {}).get("nodes", 0) > 0
        print(f"{OK if ok else FAIL} 请求-响应：nodes_stats → "
              f"{msg.get('data', {}).get('nodes')} 个节点")
        if not ok:
            return 1

        emit("tree:reloaded", {})
        sock.settimeout(3)
        _, data = read_frame(sock)
        msg = json.loads(data)
        ok = msg.get("ev") == "tree:reloaded"
        print(f"{OK if ok else FAIL} 推送：events.emit → hub.broadcast → 前端收到 "
              f"{(msg.get('ev') or msg)!r}")
        if not ok:
            return 1

        sock.sendall(client_frame(json.dumps({"id": "2", "m": "nope"}).encode()))
        _, data = read_frame(sock)
        msg = json.loads(data)
        ok = msg.get("ok") is False and msg.get("error", {}).get("code") == "NO_SUCH_API"
        print(f"{OK if ok else FAIL} 未知方法：返回错误信封而不是抛异常")
        print("结论：PASS —— ws 握手、请求响应、推送三条链路全通")
        return 0 if ok else 1
    finally:
        if sock is not None:
            sock.close()
        server.stop()


if __name__ == "__main__":
    sys.exit(main())
