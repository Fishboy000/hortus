# -*- coding: utf-8 -*-
"""流式发文件时客户端中途断开，不该把原始栈甩给 socketserver。

真实场景（2026-11-16，真窗口实测抓到）：壁纸是 mp4 视频流，浏览器 seek /
换页 / 关窗口都会掐断 Range 请求，`wfile.write` 抛 ConnectionError。
不接的话 socketserver.handle_error 会把 traceback 打进日志——壁纸是
视频流时天天发生，日志被这种「正常作息」刷屏，真错误反而被淹没。
"""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from app.platform import http_files


class _AbortSink:
    """写第一个块就掐断连接的假 socket。"""

    def __init__(self, *ignorable):
        self.count = 0

    def write(self, chunk):
        self.count += 1
        if self.count >= 2:
            raise ConnectionResetError("客户端断了")


class _FakeHandler:
    def __init__(self):
        self.headers = {}
        self.wfile = _AbortSink()

    def send_response(self, code):
        pass

    def send_header(self, key, value):
        pass

    def end_headers(self):
        pass


class _RecordingHandler(_FakeHandler):
    """记下响应头，用来核对 0 字节文件的 Content-Length。"""

    def __init__(self):
        super().__init__()
        self.status = None
        self.out = {}

    def send_response(self, code):
        self.status = code

    def send_header(self, key, value):
        self.out[key] = value


class TestStreamAbort(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name) / "壁纸.mp4"
        self.file.write_bytes(b"x" * (http_files.CHUNK * 4))   # 至少两块，确保写第二块才断

    def test_客户端断开不外抛(self):
        h = _FakeHandler()
        http_files.send_file(h, self.file, "private")   # 旧实现在这里抛 ConnectionResetError
        self.assertEqual(h.wfile.count, 2)              # 确实写到第二块才断（不是 0 块就跳过）

    def test_正常流不受影响(self):
        h = _FakeHandler()
        h.wfile = io.BytesIO()                          # 不掐断：整份发完
        http_files.send_file(h, self.file, "private")
        self.assertEqual(len(h.wfile.getvalue()), http_files.CHUNK * 4)

    def test_零字节附件不谎报长度(self):
        """0 字节文件必须发 Content-Length: 0。

        旧实现在这里发 200 + Content-Length: 1，却一个字节也写不出来，
        浏览器判 ERR_CONTENT_LENGTH_MISMATCH（附件区就是一张破图）。
        """
        empty = Path(self.tmp.name) / "空附件.txt"
        empty.write_bytes(b"")
        h = _RecordingHandler()
        h.wfile = io.BytesIO()
        http_files.send_file(h, empty, "private")
        self.assertEqual(h.status, 200)
        self.assertEqual(h.out.get("Content-Length"), "0")
        self.assertEqual(h.wfile.getvalue(), b"")

    def test_零字节附件带Range也回零长(self):
        empty = Path(self.tmp.name) / "空附件2.txt"
        empty.write_bytes(b"")
        h = _RecordingHandler()
        h.wfile = io.BytesIO()
        h.headers = {"Range": "bytes=0-1023"}
        http_files.send_file(h, empty, "private")
        self.assertEqual(h.out.get("Content-Length"), "0")
        self.assertNotIn("Content-Range", h.out)


if __name__ == "__main__":
    unittest.main()
