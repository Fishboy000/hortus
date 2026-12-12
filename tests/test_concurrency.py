"""并发入口的护栏：同一时刻只允许一个 API 调用 / 一帧 WebSocket 写出。

背景：HTTP 每个请求一线程，WS 推送来自任意后台线程。没有串行化时
「next_id = max+1」会发同一个 id，两帧 sendall 也会在 socket 上交错。
"""

from __future__ import annotations

import json
import threading
import time
import unittest

from app.api.bridge import Api, Handlers
from app.platform.ws_protocol import WsConnection


class _SlowNodes:
    """假装 Handler：记录同时在场的调用数，用来发现有没有真串行。"""

    def __init__(self):
        self.guard = threading.Lock()
        self.active = 0
        self.peak = 0
        self.seen: list[str] = []

    def create(self, params: dict) -> dict:
        with self.guard:
            self.active += 1
            self.peak = max(self.peak, self.active)
        time.sleep(0.01)
        with self.guard:
            self.seen.append(params["name"])
            self.active -= 1
        return {"ok": True, "data": {"id": len(self.seen)}}


class TestApiLock(unittest.TestCase):
    def _api(self, lock):
        fields = dict.fromkeys(Handlers._fields)
        fields["nodes"] = _SlowNodes()
        api = Api(Handlers(**fields), lock=lock)
        return api, api._nodes

    def test_invoke_serializes_concurrent_requests(self):
        api, nodes = self._api(threading.RLock())
        threads = [threading.Thread(target=api.invoke,
                                    args=("nodes_create", {"name": str(i)}))
                   for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)

        self.assertEqual(nodes.peak, 1, "同一时刻只能有一个 API 调用进入 Handler")
        self.assertEqual(sorted(nodes.seen), sorted(str(i) for i in range(8)))

    def test_without_lock_requests_can_overlap(self):
        """变异验证：拿掉锁后这个测试必须能看到并发，否则上面那条没意义。"""
        api, nodes = self._api(None)
        threads = [threading.Thread(target=api.invoke,
                                    args=("nodes_create", {"name": str(i)}))
                   for i in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
        self.assertGreater(nodes.peak, 1)


class _SlowSocket:
    def __init__(self):
        self.guard = threading.Lock()
        self.active = 0
        self.peak = 0
        self.chunks: list[bytes] = []

    def sendall(self, data: bytes) -> None:
        with self.guard:
            self.active += 1
            self.peak = max(self.peak, self.active)
        time.sleep(0.01)
        with self.guard:
            self.chunks.append(bytes(data))
            self.active -= 1


class TestWsSendLock(unittest.TestCase):
    def test_concurrent_sends_do_not_interleave(self):
        sock = _SlowSocket()
        conn = WsConnection(sock, rfile=None)
        threads = [threading.Thread(target=conn.send_json, args=({"id": i},))
                   for i in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)

        self.assertEqual(sock.peak, 1, "两帧不能同时写同一个 socket")
        self.assertEqual(len(sock.chunks), 2)
        payloads = []
        for frame in sock.chunks:
            self.assertEqual(frame[0], 0x81)          # FIN + 文本帧
            length = frame[1] & 0x7F
            payloads.append(json.loads(frame[2:2 + length]))
        self.assertEqual(sorted(p["id"] for p in payloads), [0, 1])
