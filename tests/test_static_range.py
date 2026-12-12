# -*- coding: utf-8 -*-
"""静态资源 Range 支持 http_static.send_range。

背景：Chromium 只在响应带 `Accept-Ranges: bytes` 且真能拿到 206 时，才把 `<video>`
标记成可 seek。桌宠的逐帧定位（压扁循环 / 蓄力 / 弹起）全靠 currentTime 赋值，
没有 Range 时 `seekable` 恒为 [0,0]，赋值静默失败 —— 整个动画退化成从头整段播。
2026-11-21 搬入桌宠时踩到，实测见 tools/_pet_range_trial.py。
"""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from app.platform import http_static


class _FakeHandler:
    def __init__(self, root: Path, headers=None):
        self.root = root
        self.headers = headers or {}
        self.status = None
        self.sent = {}
        self.wfile = io.BytesIO()
        self._etag = None
        self._cache_control = None
        self._accept_ranges = False

    def translate_path(self, path):
        return str(self.root / path.lstrip("/"))

    def send_response(self, code):
        self.status = code

    def send_header(self, key, value):
        self.sent.setdefault(key, []).append(value)

    def end_headers(self):
        pass

    def guess_type(self, name):
        return "video/webm" if name.endswith(".webm") else "text/plain"

    def send_error(self, code, message=""):
        self.status = code


class TestStaticRange(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.blob = bytes(range(256))
        self.file = self.root / "clip.webm"
        self.file.write_bytes(self.blob)

    def _h(self, rng):
        return _FakeHandler(self.root, {"Range": rng})

    def test_no_range_not_taken(self):
        h = _FakeHandler(self.root)
        self.assertFalse(http_static.prepare_static(h, "/clip.webm"))
        self.assertIsNone(h.status)                 # 200 由标准库输出
        self.assertTrue(h._accept_ranges)           # 但要让浏览器知道可以 range

    def test_range_head(self):
        h = self._h("bytes=0-99")
        self.assertTrue(http_static.prepare_static(h, "/clip.webm"))
        self.assertEqual(h.status, 206)
        self.assertEqual(h.sent["Content-Range"], ["bytes 0-99/256"])
        self.assertEqual(h.sent["Content-Length"], ["100"])
        self.assertEqual(h.wfile.getvalue(), self.blob[:100])

    def test_range_open_end(self):
        h = self._h("bytes=200-")
        self.assertTrue(http_static.prepare_static(h, "/clip.webm"))
        self.assertEqual(h.sent["Content-Range"], ["bytes 200-255/256"])
        self.assertEqual(h.wfile.getvalue(), self.blob[200:])

    def test_range_suffix(self):
        h = self._h("bytes=-50")
        self.assertTrue(http_static.prepare_static(h, "/clip.webm"))
        self.assertEqual(h.sent["Content-Range"], ["bytes 206-255/256"])
        self.assertEqual(len(h.wfile.getvalue()), 50)

    def test_range_end_beyond_size_clamped(self):
        h = self._h("bytes=250-9999")
        self.assertTrue(http_static.prepare_static(h, "/clip.webm"))
        self.assertEqual(h.sent["Content-Range"], ["bytes 250-255/256"])

    def test_bad_header_falls_back(self):
        h = self._h("chars=0-99")
        self.assertFalse(http_static.prepare_static(h, "/clip.webm"))
        self.assertIsNone(h.status)                 # 交回标准库出整文件

    def test_empty_file_not_taken(self):
        (self.root / "empty.webm").write_bytes(b"")
        h = self._h("bytes=0-99")
        self.assertFalse(http_static.prepare_static(h, "/empty.webm"))

    def test_304_still_carries_etag_once(self):
        h = _FakeHandler(self.root)
        http_static.prepare_static(h, "/clip.webm")
        etag = h._etag
        h2 = _FakeHandler(self.root, {"If-None-Match": etag})
        self.assertTrue(http_static.prepare_static(h2, "/clip.webm"))
        self.assertEqual(h2.status, 304)
        self.assertEqual(h2.sent["ETag"], [etag])
        self.assertIsNone(h2._etag)                 # 已消费，end_headers 不会重复发


if __name__ == "__main__":
    unittest.main()
