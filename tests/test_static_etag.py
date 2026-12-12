# -*- coding: utf-8 -*-
"""静态资源条件缓存 http_static：ETag 登记、304 命中、改动即失效。

fake handler 口径同 test_attachment_thumb.py；文件都在临时目录，不碰真实 web/。
"""

from __future__ import annotations

import os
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
        self._etag = None
        self._cache_control = None

    def translate_path(self, path):
        return str(self.root / path.lstrip("/"))

    def send_response(self, code):
        self.status = code

    def send_header(self, key, value):
        self.sent.setdefault(key, []).append(value)

    def end_headers(self):
        pass


class TestStaticEtag(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.file = self.root / "ui.js"
        self.file.write_text("console.log(1);", encoding="utf-8")

    def test_registers_etag_and_no_cache(self):
        h = _FakeHandler(self.root)
        self.assertFalse(http_static.prepare_static(h, "/ui.js"))
        self.assertTrue(h._etag.startswith('"'))
        self.assertEqual(h._cache_control, "no-cache")
        self.assertIsNone(h.status)              # 200 由标准库文件输出走

    def test_match_returns_304(self):
        h = _FakeHandler(self.root)
        http_static.prepare_static(h, "/ui.js")
        etag = h._etag
        h2 = _FakeHandler(self.root, {"If-None-Match": etag})
        self.assertTrue(http_static.prepare_static(h2, "/ui.js"))
        self.assertEqual(h2.status, 304)
        self.assertEqual(h2.sent["ETag"], [etag])

    def test_match_in_etag_list(self):
        h = _FakeHandler(self.root)
        http_static.prepare_static(h, "/ui.js")
        h2 = _FakeHandler(self.root, {"If-None-Match": '"other", ' + h._etag})
        self.assertTrue(http_static.prepare_static(h2, "/ui.js"))

    def test_content_change_invalidates(self):
        h = _FakeHandler(self.root)
        http_static.prepare_static(h, "/ui.js")
        old = h._etag
        self.file.write_text("console.log(22222);", encoding="utf-8")
        h2 = _FakeHandler(self.root, {"If-None-Match": old})
        self.assertFalse(http_static.prepare_static(h2, "/ui.js"))
        self.assertNotEqual(h2._etag, old)

    def test_same_size_mtime_change_invalidates(self):
        h = _FakeHandler(self.root)
        http_static.prepare_static(h, "/ui.js")
        old = h._etag
        st = self.file.stat()
        os.utime(self.file, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        h2 = _FakeHandler(self.root, {"If-None-Match": old})
        self.assertFalse(http_static.prepare_static(h2, "/ui.js"))
        self.assertNotEqual(h2._etag, old)       # 同尺寸只改 mtime 也要失效

    def test_directory_untouched(self):
        h = _FakeHandler(self.root)
        self.assertFalse(http_static.prepare_static(h, "/"))
        self.assertIsNone(h._etag)
        self.assertIsNone(h._cache_control)

    def test_missing_file_untouched(self):
        h = _FakeHandler(self.root)
        self.assertFalse(http_static.prepare_static(h, "/no_such.js"))
        self.assertIsNone(h._etag)


if __name__ == "__main__":
    unittest.main()