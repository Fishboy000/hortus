# -*- coding: utf-8 -*-
"""视频封面（`/attachment/<id>/cover`）：只认视频、只收 JPEG、照片那张小图不许被顶掉。

AVI / MKV / HEVC 这些浏览器解不出的容器，封面只能由后端 ffmpeg 抽 —— 所以
"哪些后缀算视频"和"POST 回传能不能写"这两条闸门错了，用户看到的就是永久文字块
或者一张被视频帧覆盖掉的照片缩略图。全部落在临时目录，不碰真实 attachments。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.config import CONFIG
from app.platform import http_covers

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64 + b"\xff\xd9"


class _TmpData(unittest.TestCase):
    """把 data_dir 指到临时目录：缩略图/封面缓存全写在里面，测试完随 tmp 消失。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self._old = CONFIG["data_dir"]
        CONFIG["data_dir"] = self.root
        self.addCleanup(lambda: CONFIG.__setitem__("data_dir", self._old))

    def video(self, name="金洋洋.avi") -> Path:
        path = self.root / name
        path.write_bytes(b"\x00" * 2048)          # 内容不重要：命中缓存的用例不会真解
        return path


class TestSuffixGate(_TmpData):
    def test_avi_is_a_video(self):
        self.assertIn(".avi", http_covers.VIDEO_SUFFIX)
        self.assertIn(".mkv", http_covers.VIDEO_SUFFIX)

    def test_photo_has_no_cover(self):
        shot = self.root / "辣椒.jpg"
        shot.write_bytes(b"\x00")
        self.assertIsNone(http_covers.cover_for(shot, 96))   # 照片有自己的 PIL 小图

    def test_photo_post_is_rejected(self):
        shot = self.root / "辣椒.jpg"
        shot.write_bytes(b"\x00")
        self.assertFalse(http_covers.save_cover(shot, 96, JPEG))


class TestSaveCover(_TmpData):
    def test_accepts_jpeg_and_cache_hits_afterwards(self):
        src = self.video()
        self.assertTrue(http_covers.save_cover(src, 96, JPEG))
        hit = http_covers.cover_for(src, 96)               # 已有封面：不该再起 ffmpeg
        self.assertIsNotNone(hit)
        self.assertEqual(hit.read_bytes(), JPEG)

    def test_rejects_non_jpeg(self):
        src = self.video()
        self.assertFalse(http_covers.save_cover(src, 96, b"\x89PNG\r\n\x1a\n" + b"\x00" * 32))
        self.assertFalse(http_covers.save_cover(src, 96, b""))
        self.assertIsNone(http_covers.cover_for(src, 96))

    def test_rejects_oversize(self):
        src = self.video()
        big = b"\xff\xd8" + b"\x00" * (http_covers.MAX_COVER_BYTES + 1)
        self.assertFalse(http_covers.save_cover(src, 96, big))

    def test_width_is_part_of_the_key(self):
        src = self.video()
        self.assertTrue(http_covers.save_cover(src, 96, JPEG))
        self.assertNotEqual(http_covers.cover_path(src, 96), http_covers.cover_path(src, 320))


class TestFfmpegFallback(_TmpData):
    def test_no_ffmpeg_means_no_cover(self):
        src = self.video()
        with mock.patch.object(http_covers, "_ffmpeg_exe", return_value=None):
            self.assertIsNone(http_covers.cover_for(src, 96))

    def test_ffmpeg_frame_is_picked_up(self):
        """真 ffmpeg 缺席时用假实现顶替：验证 cover_for 会把抽出来的文件认下来。"""
        src = self.video()

        def fake_frame(_src, dst, _width):
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(JPEG)
            return True

        with mock.patch.object(http_covers, "_ffmpeg_frame", side_effect=fake_frame):
            hit = http_covers.cover_for(src, 96)
        self.assertIsNotNone(hit)
        self.assertEqual(hit.read_bytes(), JPEG)


if __name__ == "__main__":
    unittest.main()
