# -*- coding: utf-8 -*-
"""附件 HTTP 层：缩略图缓存 + ETag/304。

缩略图只写临时目录（CONFIG.data_dir 被 patch 到 tmp），绝不碰真实 attachments
（17GB 家当）和真实 data/cache。
"""

from __future__ import annotations

import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.config import CONFIG
from app.platform import http_files

try:
    from PIL import Image
    HAVE_PIL = True
except ImportError:                    # 依赖缺席时缩略图自动回退原图，不挡测试
    HAVE_PIL = False


class _FakeHandler:
    """只记录状态/头，够 send_file 与 serve_attachment 用。"""

    def __init__(self, headers=None, path="/attachment/att_1"):
        self.headers = headers or {}
        self.path = path
        self.wfile = io.BytesIO()
        self.status = None
        self.sent = {}
        self.server = None

    def send_response(self, code):
        self.status = code

    def send_header(self, key, value):
        self.sent.setdefault(key, []).append(value)

    def end_headers(self):
        pass

    def send_error(self, code, message=None):
        self.status = code

    def _send_json(self, payload, status=200):
        self.status = status
        self.payload = payload


class _FakeService:
    def __init__(self, path):
        self.path = path

    def file_for(self, ref):
        return self.path, "ok"


class TestThumb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _image(self, name="a.jpg", size=(800, 600), color="red"):
        if not HAVE_PIL:
            self.skipTest("Pillow 缺席")
        src = self.root / "src" / name
        src.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", size, color).save(src, "JPEG")
        return src

    @unittest.skipUnless(HAVE_PIL, "Pillow 缺席时回退原图")
    def test_thumb_is_small_and_reused(self):
        src = self._image()
        with mock.patch.dict(CONFIG, {"data_dir": self.root}):
            cache = http_files.make_thumb(src, 96)
            self.assertIsNotNone(cache)
            with Image.open(cache) as im:
                self.assertLessEqual(max(im.size), 96)
            self.assertEqual(http_files.make_thumb(src, 96), cache)

    @unittest.skipUnless(HAVE_PIL, "Pillow 缺席时回退原图")
    def test_cache_key_follows_source(self):
        src = self._image()
        with mock.patch.dict(CONFIG, {"data_dir": self.root}):
            before = http_files.make_thumb(src, 96)
            self._image(size=(400, 300), color="blue")
            after = http_files.make_thumb(src, 96)
        self.assertNotEqual(before, after)

    def test_non_image_returns_none(self):
        src = self.root / "a.txt"
        src.write_text("hi", encoding="utf-8")
        with mock.patch.dict(CONFIG, {"data_dir": self.root}):
            self.assertIsNone(http_files.make_thumb(src, 96))

    def test_width_whitelist(self):
        self.assertIsNone(http_files.thumb_width({}))
        self.assertIsNone(http_files.thumb_width({"w": ["abc"]}))
        self.assertIsNone(http_files.thumb_width({"w": ["512"]}))   # 不在白名单
        self.assertEqual(http_files.thumb_width({"w": ["96"]}), 96)


class TestServe(unittest.TestCase):
    def setUp(self):
        if not HAVE_PIL:
            self.skipTest("Pillow 缺席")
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.src = self.root / "a.jpg"
        Image.new("RGB", (800, 600), "red").save(self.src, "JPEG")
        patcher = mock.patch.dict(CONFIG, {"data_dir": self.root})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _handler(self, query=""):
        h = _FakeHandler(path=f"/attachment/att_1{query}")
        h.server = mock.Mock(attachments=_FakeService(self.src))
        return h

    def test_etag_then_304(self):
        h1 = self._handler()
        http_files.serve_attachment(h1, h1.path, "/attachment/")
        self.assertEqual(h1.status, 200)
        self.assertEqual(h1.wfile.getvalue(), self.src.read_bytes())
        etag = h1.sent["ETag"][0]
        self.assertEqual(h1._cache_control, http_files.CACHE_ORIGINAL)

        h2 = _FakeHandler({"If-None-Match": etag}, h1.path)
        h2.server = h1.server
        http_files.serve_attachment(h2, h2.path, "/attachment/")
        self.assertEqual(h2.status, 304)
        self.assertEqual(h2.wfile.getvalue(), b"")

    def test_whitelisted_width_serves_thumb(self):
        h = self._handler("?w=96")
        http_files.serve_attachment(h, h.path, "/attachment/")
        self.assertEqual(h.status, 200)
        self.assertEqual(h.sent["Content-Type"], ["image/jpeg"])
        self.assertLess(len(h.wfile.getvalue()), self.src.stat().st_size)
        self.assertEqual(h._cache_control, http_files.CACHE_THUMB)

    def test_unknown_width_falls_back_to_original(self):
        h = self._handler("?w=777")
        http_files.serve_attachment(h, h.path, "/attachment/")
        self.assertEqual(h.status, 200)
        self.assertEqual(h.wfile.getvalue(), self.src.read_bytes())


class TestThumbPrune(unittest.TestCase):
    """缓存只增不减的回收口径：按 mtime 淘汰最旧，够数就不动。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.root / "cache" / "thumbs"
        self.dir.mkdir(parents=True)
        patcher = mock.patch.dict(CONFIG, {"data_dir": self.root})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _make(self, count, base=1_600_000_000):
        """造 count 张假缩略图，mtime 依次变新（淘汰顺序靠它）。"""
        paths = []
        for i in range(count):
            path = self.dir / f"k{i}-96-1-1.jpg"
            path.write_bytes(b"x")
            os.utime(path, ns=(base + i, base + i))
            paths.append(path)
        return paths

    def _left(self):
        return sorted(p.name for p in self.dir.glob("*.jpg"))

    def test_超出上限时淘汰最旧的(self):
        paths = self._make(5)
        self.assertEqual(http_files.prune_thumbs(limit=3), 2)
        self.assertEqual(self._left(), sorted(p.name for p in paths[-3:]))

    def test_没超上限不动(self):
        self._make(2)
        self.assertEqual(http_files.prune_thumbs(limit=5), 0)
        self.assertEqual(len(self._left()), 2)

    def test_抽检计数到了才扫目录(self):
        """每 THUMB_PRUNE_EVERY 次生成才扫一遍，不是每次生成都扫。"""
        self._make(4)
        before = http_files._THUMB_BUILDS
        with mock.patch.dict(CONFIG, {"attachment_thumb_max_files": 1}):
            for _ in range(http_files.THUMB_PRUNE_EVERY):
                http_files._maybe_prune()
        self.assertEqual(len(self._left()), 1)
        self.assertGreater(http_files._THUMB_BUILDS, before)


if __name__ == "__main__":
    unittest.main()
