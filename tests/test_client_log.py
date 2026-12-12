# -*- coding: utf-8 -*-
"""前端异常回传 /__client_log：落日志、60 秒去重、坏报文不挂线程。

只测 platform/http_clientlog.py 纯函数层，fake handler 口径同
test_attachment_thumb.py；不碰真实 data/ 与 logs/。
"""

from __future__ import annotations

import io
import json
import unittest

from app.platform import http_clientlog


class _FakeHandler:
    def __init__(self, body: bytes, headers=None):
        self.headers = headers if headers is not None else {
            "Content-Length": str(len(body))}
        self.rfile = io.BytesIO(body)
        self.close_connection = False
        self.status = None
        self.payload = None

    def _send_json(self, payload, status=200):
        self.status = status
        self.payload = payload


def _body(message="G.xxx is not a function", **extra):
    payload = {"kind": "error", "message": message, "source": "js/views/docview.js",
               "line": 12, "col": 3, "stack": "TypeError: ..."}
    payload.update(extra)
    return json.dumps(payload).encode("utf-8")


class TestClientLog(unittest.TestCase):
    def setUp(self):
        http_clientlog._seen.clear()

    def test_error_lands_in_log(self):
        h = _FakeHandler(_body())
        with self.assertLogs("app.platform.http_clientlog", level="ERROR") as cm:
            http_clientlog.receive_client_log(h)
        self.assertEqual(h.status, 200)
        self.assertTrue(h.payload["ok"])
        self.assertIn("G.xxx is not a function", cm.output[0])
        self.assertIn("js/views/docview.js", cm.output[0])

    def test_same_message_deduped_within_window(self):
        with self.assertLogs("app.platform.http_clientlog", level="ERROR") as cm:
            http_clientlog.receive_client_log(_FakeHandler(_body()))
            http_clientlog.receive_client_log(_FakeHandler(_body()))
        self.assertEqual(len(cm.output), 1)

    def test_different_message_not_deduped(self):
        with self.assertLogs("app.platform.http_clientlog", level="ERROR") as cm:
            http_clientlog.receive_client_log(_FakeHandler(_body("第一个错")))
            http_clientlog.receive_client_log(_FakeHandler(_body("第二个错")))
        self.assertEqual(len(cm.output), 2)

    def test_expired_message_logged_again(self):
        with self.assertLogs("app.platform.http_clientlog", level="ERROR") as cm:
            http_clientlog.receive_client_log(_FakeHandler(_body()))
            key = next(iter(http_clientlog._seen))
            http_clientlog._seen[key] -= http_clientlog.DEDUP_WINDOW + 1
            http_clientlog.receive_client_log(_FakeHandler(_body()))
        self.assertEqual(len(cm.output), 2)

    def test_empty_message_accepted_but_not_logged(self):
        h = _FakeHandler(_body(message=""))
        http_clientlog.receive_client_log(h)
        self.assertEqual(h.status, 200)
        self.assertFalse(http_clientlog._seen)

    def test_bad_json_rejected(self):
        h = _FakeHandler(b"{not json")
        http_clientlog.receive_client_log(h)
        self.assertEqual(h.status, 400)

    def test_non_object_rejected(self):
        h = _FakeHandler(b"[1,2]")
        http_clientlog.receive_client_log(h)
        self.assertEqual(h.status, 400)

    def test_oversized_declared_length_not_read(self):
        # 声明 1MB 但只发 10 字节：读 body 会把线程挂死，必须直接拒绝并关连接
        h = _FakeHandler(b"0123456789", headers={
            "Content-Length": str(http_clientlog.MAX_LOG_BYTES + 1)})
        http_clientlog.receive_client_log(h)
        self.assertEqual(h.status, 400)
        self.assertTrue(h.close_connection)
        self.assertEqual(h.rfile.tell(), 0)

    def test_negative_length_not_read(self):
        h = _FakeHandler(b"x", headers={"Content-Length": "-1"})
        http_clientlog.receive_client_log(h)
        self.assertEqual(h.status, 400)
        self.assertTrue(h.close_connection)

    def test_fields_truncated(self):
        h = _FakeHandler(_body(message="长" * 900, stack="s" * 5000))
        with self.assertLogs("app.platform.http_clientlog", level="ERROR") as cm:
            http_clientlog.receive_client_log(h)
        self.assertLess(len(cm.output[0]), 3000)


if __name__ == "__main__":
    unittest.main()