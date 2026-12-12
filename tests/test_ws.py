"""WebSocket 传输层测试：握手、帧编解码、连接池请求-响应、真实服务端到端。

不需要浏览器：客户端侧用 socket 手写握手 + 掩码帧（RFC6455 要求客户端必须掩码），
正好顺便验证服务端能正确解掩码。
"""

from __future__ import annotations

import base64
import json
import socket
import struct
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.platform.http_ports import UNSAFE_PORTS, bind_safe
from app.platform.http_server import WebServer
from app.platform import ws_protocol
from app.platform.ws_hub import Hub
from app.platform.ws_protocol import (OP_CLOSE, OP_CONT, OP_PONG, OP_TEXT,
                                      WsConnection, WsError, accept_key,
                                      encode_frame, encode_text, is_upgrade)


# ---------------------------------------------------------------- 客户端小工具
def client_frame(payload: bytes, opcode: int = OP_TEXT, fin: bool = True) -> bytes:
    """客户端 → 服务端：必须掩码。fin=False 用于分片消息。"""
    mask = b"\x11\x22\x33\x44"
    body = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
    n = len(payload)
    first = (0x80 if fin else 0x00) | opcode
    if n < 126:
        head = bytes([first, 0x80 | n])
    elif n < 65536:
        head = bytes([first, 0x80 | 126]) + struct.pack(">H", n)
    else:
        head = bytes([first, 0x80 | 127]) + struct.pack(">Q", n)
    return head + mask + body


def read_frame(sock: socket.socket) -> tuple[int, bytes]:
    """服务端 → 客户端：不掩码，直接读。"""
    b1, b2 = _read_exact(sock, 2)
    opcode = b1 & 0x0F
    n = b2 & 0x7F
    if n == 126:
        n = struct.unpack(">H", _read_exact(sock, 2))[0]
    elif n == 127:
        n = struct.unpack(">Q", _read_exact(sock, 8))[0]
    return opcode, _read_exact(sock, n) if n else b""


def _read_exact(sock: socket.socket, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise AssertionError("连接提前关闭")
        buf += chunk
    return buf


class FakeApi:
    """最小 api：只要 invoke 能返回信封，Hub 就能工作。"""

    def __init__(self):
        self.calls = []

    def invoke(self, name, params):
        self.calls.append((name, params))
        if name == "echo":
            return {"ok": True, "data": params}
        return {"ok": False, "error": {"code": "NO_SUCH_API", "message": name}}


# ---------------------------------------------------------------- 协议单元
class TestHandshake(unittest.TestCase):
    def test_rfc6455_sample(self):
        """RFC6455 §1.3 的官方示例。"""
        self.assertEqual(accept_key("dGhlIHNhbXBsZSBub25jZQ=="),
                         "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_is_upgrade(self):
        class H(dict):
            def get(self, k, d=None):
                return super().get(k.lower(), d)

        yes = H({"upgrade": "websocket", "connection": "Upgrade"})
        no = H({"upgrade": "", "connection": "keep-alive"})
        self.assertTrue(is_upgrade(yes))
        self.assertFalse(is_upgrade(no))


class TestFrames(unittest.TestCase):
    def test_length_classes(self):
        for size, head in ((5, 2), (200, 4), (70000, 10)):
            frame = encode_frame(b"x" * size)
            self.assertEqual(len(frame), head + size, f"{size} 字节长度头不对")

    def test_text_roundtrip_through_socketpair(self):
        left, right = socket.socketpair()
        try:
            conn = WsConnection(left, left.makefile("rb"))
            right.sendall(client_frame('{"id":"1"}'.encode("utf-8")))
            opcode, text = conn.recv_message()
            self.assertEqual(opcode, OP_TEXT)
            self.assertEqual(json.loads(text), {"id": "1"})
        finally:
            left.close()
            right.close()

    def test_ping_answered_with_pong(self):
        left, right = socket.socketpair()
        try:
            conn = WsConnection(left, left.makefile("rb"))
            right.sendall(client_frame(b"hi", OP_PONG))
            right.sendall(client_frame(b"", 0x9))       # ping
            right.sendall(client_frame(b'{"id":"2"}'))
            opcode, text = conn.recv_message()          # 跳过 pong，拿到文本
            self.assertEqual(opcode, OP_TEXT)
            frame_op, _ = read_frame(right)             # 服务端回了 pong
            self.assertEqual(frame_op, OP_PONG)
        finally:
            left.close()
            right.close()

    def test_close_frame_ends_connection(self):
        left, right = socket.socketpair()
        try:
            conn = WsConnection(left, left.makefile("rb"))
            right.sendall(client_frame(struct.pack(">H", 1000), OP_CLOSE))
            opcode, text = conn.recv_message()
            self.assertEqual(opcode, OP_CLOSE)
            self.assertIsNone(text)
            self.assertTrue(conn.closed)
        finally:
            left.close()
            right.close()

    def test_truncated_frame_raises(self):
        left, right = socket.socketpair()
        try:
            conn = WsConnection(left, left.makefile("rb"))
            right.sendall(b"\x81")                       # 只有半个头
            right.shutdown(socket.SHUT_WR)
            with self.assertRaises(WsError):
                conn.recv_message()
        finally:
            left.close()
            right.close()

    def test_未掩码客户端帧被拒(self):
        """RFC 6455 §5.1：客户端帧必须掩码。旧实现不校验，裸帧照样解析。"""
        left, right = socket.socketpair()
        try:
            conn = WsConnection(left, left.makefile("rb"))
            right.sendall(bytes([0x81, 2]) + b"hi")      # 不带 mask 位
            with self.assertRaises(WsError):
                conn.recv_message()
        finally:
            left.close()
            right.close()

    def test_分片消息总量超限被拒(self):
        """单帧上限挡不住分片累积：两个 6 字节分片必须撞上 8 字节的消息上限。"""
        left, right = socket.socketpair()
        try:
            conn = WsConnection(left, left.makefile("rb"))
            with mock.patch.object(ws_protocol, "MAX_MESSAGE", 8):
                right.sendall(client_frame(b"aaaaaa", OP_TEXT, fin=False))
                right.sendall(client_frame(b"bbbbbb", OP_CONT, fin=True))
                with self.assertRaises(WsError):
                    conn.recv_message()
        finally:
            left.close()
            right.close()


# ---------------------------------------------------------------- 连接池
class TestHubOverSocket(unittest.TestCase):
    def test_request_response_envelope(self):
        left, right = socket.socketpair()
        hub = Hub(FakeApi())
        thread = threading.Thread(target=hub.serve, args=(WsConnection(left, left.makefile("rb")),),
                                  daemon=True)
        thread.start()
        try:
            right.sendall(client_frame(b'{"id":"7","m":"echo","p":{"q":1}}'))
            opcode, data = read_frame(right)
            msg = json.loads(data)
            self.assertEqual(opcode, OP_TEXT)
            self.assertEqual(msg["id"], "7")
            self.assertTrue(msg["ok"])
            self.assertEqual(msg["data"], {"q": 1})
        finally:
            right.close()
            left.close()

    def test_unknown_method_returns_error_envelope(self):
        left, right = socket.socketpair()
        hub = Hub(FakeApi())
        threading.Thread(target=hub.serve, args=(WsConnection(left, left.makefile("rb")),),
                         daemon=True).start()
        try:
            right.sendall(client_frame(b'{"id":"8","m":"nope","p":{}}'))
            _, data = read_frame(right)
            msg = json.loads(data)
            self.assertFalse(msg["ok"])
            self.assertEqual(msg["error"]["code"], "NO_SUCH_API")
        finally:
            right.close()
            left.close()

    def test_non_object_json_gets_envelope_not_disconnect(self):
        """合法 JSON 但不是对象（`[]`）：以前 `msg.get` 抛 AttributeError，
        `serve()` 只捕 `WsError`，读线程带着整条连接崩掉——客户端只看到 1006、
        收不到任何错误信封（2026-11-28 体检 P2-23）。"""
        left, right = socket.socketpair()
        hub = Hub(FakeApi())
        threading.Thread(target=hub.serve, args=(WsConnection(left, left.makefile("rb")),),
                         daemon=True).start()
        right.settimeout(5)                       # 没回帧就别把测试挂死
        try:
            right.sendall(client_frame(b"[]"))
            opcode, data = read_frame(right)
            msg = json.loads(data)
            self.assertEqual(opcode, OP_TEXT)
            self.assertFalse(msg["ok"])
            self.assertEqual(msg["error"]["code"], "BAD_REQUEST")
            # 连接必须还活着：再打一枪要能正常收到响应
            right.sendall(client_frame(b'{"id":"9","m":"echo","p":{}}'))
            _, data2 = read_frame(right)
            self.assertEqual(json.loads(data2)["id"], "9")
        finally:
            right.close()
            left.close()

    def test_broadcast_reaches_peer(self):
        left, right = socket.socketpair()
        hub = Hub(FakeApi())
        threading.Thread(target=hub.serve, args=(WsConnection(left, left.makefile("rb")),),
                         daemon=True).start()
        try:
            for _ in range(50):                      # 等 serve 把连接登记进池
                if hub.peers:
                    break
                threading.Event().wait(0.01)
            hub.broadcast("node:updated", {"id": 42})
            _, data = read_frame(right)
            msg = json.loads(data)
            self.assertEqual(msg["ev"], "node:updated")
            self.assertEqual(msg["p"], {"id": 42})
        finally:
            right.close()
            left.close()


# ---------------------------------------------------------------- 端到端
class TestServerEndToEnd(unittest.TestCase):
    """真起一个 WebServer，走完整握手 + 一次调用 + 一次推送。"""

    @classmethod
    def setUpClass(cls):
        cls.hub = Hub(FakeApi())
        cls.server = WebServer(Path(__file__).resolve().parent.parent / "web",
                               "127.0.0.1", 0, api=FakeApi(), hub=cls.hub)
        cls.url = cls.server.start()
        cls.port = cls.server.port

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def _connect(self):
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        key = base64.b64encode(b"0123456789abcdef").decode()
        req = ("GET /ws HTTP/1.1\r\nHost: 127.0.0.1\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
               "Sec-WebSocket-Version: 13\r\n\r\n")
        sock.sendall(req.encode("ascii"))
        head = b""
        while b"\r\n\r\n" not in head:
            head += sock.recv(1)
        self.assertIn(b"101 Switching Protocols", head)
        self.assertIn(accept_key(key).encode("ascii"), head)
        return sock

    def test_handshake_and_call(self):
        sock = self._connect()
        try:
            sock.sendall(client_frame(b'{"id":"1","m":"echo","p":{"v":"ok"}}'))
            _, data = read_frame(sock)
            msg = json.loads(data)
            self.assertEqual(msg["id"], "1")
            self.assertTrue(msg["ok"])
            self.assertEqual(msg["data"], {"v": "ok"})
        finally:
            sock.close()

    def test_push_arrives_on_live_connection(self):
        sock = self._connect()
        try:
            sock.sendall(client_frame(b'{"id":"1","m":"echo","p":{}}'))
            read_frame(sock)                          # 先确保连接已登记
            self.hub.broadcast("tree:reloaded", {})
            _, data = read_frame(sock)
            msg = json.loads(data)
            self.assertEqual(msg["ev"], "tree:reloaded")
        finally:
            sock.close()


# ---------------------------------------------------------------- 端口安全
class TestPortSafety(unittest.TestCase):
    """系统分配的临时端口不能落在 Chromium 的封禁表里。

    2026-11-11 实测事故：本机动态端口范围 1024~15000，某次启动分到 6566，
    服务正常在跑，浏览器却直接报 ERR_UNSAFE_PORT，整个花园打不开。
    """

    def test_6566_is_blocked(self):
        self.assertIn(6566, UNSAFE_PORTS, "6566 是 Chromium 封禁端口，必须进表")

    def test_blocked_port_is_retried(self):
        made = []
        seq = [6566, 7001]

        class _Fake:
            def __init__(self, addr, handler):
                self.server_address = (addr[0], seq.pop(0))
                self.closed = False
                made.append(self)

            def server_close(self):
                self.closed = True

        bound = bind_safe(_Fake, "127.0.0.1", 0, None)
        self.assertEqual(bound.server_address[1], 7001, "撞到封禁端口要换一个")
        self.assertEqual(len(made), 2)
        self.assertTrue(made[0].closed, "被放弃的那个要先释放，不能泄漏")

    def test_explicit_port_is_kept(self):
        class _Fake:
            def __init__(self, addr, handler):
                self.server_address = addr
                self.closed = False

            def server_close(self):
                self.closed = True

        bound = bind_safe(_Fake, "127.0.0.1", 6566, None)
        self.assertEqual(bound.server_address[1], 6566, "显式配置的端口不擅自改")

    def test_real_binds_avoid_blocked_ports(self):
        web = Path(__file__).resolve().parent.parent / "web"
        for _ in range(12):
            srv = WebServer(web, "127.0.0.1", 0)
            try:
                srv.start()
                self.assertNotIn(srv.port, UNSAFE_PORTS, "真实绑定到 %s 会打不开" % srv.port)
            finally:
                srv.stop()


if __name__ == "__main__":
    unittest.main()
