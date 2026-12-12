# -*- coding: utf-8 -*-
"""视频封面的边界：脏文件、并发、写不进去——这些只在真实使用里才会撞上。

并发那几条是回归重点：12 个请求同时要同一张封面时，之前的实现会让多个 ffmpeg
抢同一个 tmp（名字只带 pid），先完成的替换成功后其余报 WinError 5，异常冒到
handler 直接断连接。现在按缓存文件分别加锁 + uuid tmp，必须保证「只抽一次、都拿到图」。
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from app.config import CONFIG
from app.platform import http_covers

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64 + b"\xff\xd9"


class _TmpData(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        old = CONFIG["data_dir"]
        CONFIG["data_dir"] = self.root
        self.addCleanup(lambda: CONFIG.__setitem__("data_dir", old))

    def video(self, name="金洋洋.avi", blob=b"\x00" * 2048) -> Path:
        path = self.root / "media" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
        return path

    def leftovers(self) -> list[Path]:
        cache = self.root / "cache" / "thumbs"
        return list(cache.glob(".*.tmp*")) if cache.exists() else []


class TestDirtyFiles(_TmpData):
    def test_empty_video_is_not_a_crash(self):
        src = self.video("空的.avi", b"")
        self.assertIsNone(http_covers.cover_for(src, 96))

    def test_upper_case_suffix_still_a_video(self):
        src = self.video("大写.AVI")
        self.assertTrue(http_covers.save_cover(src, 96, JPEG))
        self.assertIsNotNone(http_covers.cover_for(src, 96))

    def test_mixed_case_suffix(self):
        src = self.video("混合.Mp4")
        self.assertTrue(http_covers.save_cover(src, 96, JPEG))

    def test_unknown_suffix_has_no_cover(self):
        src = self.video("文档.txt")
        self.assertIsNone(http_covers.cover_for(src, 96))
        self.assertFalse(http_covers.save_cover(src, 96, JPEG))

    @unittest.skipUnless(http_covers._ffmpeg_exe(), "环境里没有 ffmpeg")
    def test_corrupt_video_leaves_no_tmp(self):
        """随机字节但后缀是 .avi：ffmpeg 解不出，要干净地返回 None，不留半截文件。"""
        src = self.video("坏的.avi", os.urandom(4096))
        t = time.time()
        self.assertIsNone(http_covers.cover_for(src, 96))
        self.assertLess(time.time() - t, http_covers.FFMPEG_WAIT * 2 + 2)
        self.assertEqual(self.leftovers(), [])


class TestSizeBoundary(_TmpData):
    def test_exactly_max_is_accepted(self):
        src = self.video()
        blob = b"\xff\xd8" + b"\x00" * (http_covers.MAX_COVER_BYTES - 2)
        self.assertEqual(len(blob), http_covers.MAX_COVER_BYTES)
        self.assertTrue(http_covers.save_cover(src, 96, blob))

    def test_one_byte_over_is_rejected(self):
        src = self.video()
        blob = b"\xff\xd8" + b"\x00" * (http_covers.MAX_COVER_BYTES - 1)
        self.assertFalse(http_covers.save_cover(src, 96, blob))

    def test_soi_prefix_only(self):
        """只有 JPEG 头、后面是空的：按契约收下（浏览器 load 时会报错，前端会重抽覆盖）。"""
        src = self.video()
        self.assertTrue(http_covers.save_cover(src, 96, b"\xff\xd8"))


class TestDiskFailures(_TmpData):
    def test_unwritable_cache_does_not_raise(self):
        src = self.video()
        with mock.patch("pathlib.Path.mkdir", side_effect=OSError("readonly")):
            self.assertFalse(http_covers.save_cover(src, 96, JPEG))
            with mock.patch.object(http_covers, "_ffmpeg_exe", return_value="ffmpeg"):
                self.assertIsNone(http_covers.cover_for(src, 96))

    def test_replace_loses_race_but_target_exists(self):
        """别人刚写好、自己 replace 失败：要认成成功，别让请求白跑。"""
        src = self.video()
        dst = http_covers.cover_path(src, 96)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(JPEG)

        def fake_run(cmd, **_k):
            # ffmpeg 命令的最后一项就是输出 tmp；模拟它写出了半张图
            Path(cmd[-1]).write_bytes(b"\xff\xd8partial")

        with mock.patch.object(http_covers, "_ffmpeg_exe", return_value="ffmpeg"), \
             mock.patch.object(http_covers.subprocess, "run", side_effect=fake_run), \
             mock.patch.object(http_covers.os, "replace", side_effect=PermissionError("busy")):
            self.assertTrue(http_covers._ffmpeg_frame(src, dst, 96))   # dst 在 → 算成功
        self.assertEqual(self.leftovers(), [])

    def test_save_replace_access_denied_follows_existing_target(self):
        """并发回传撞上瞬时锁：目标在 → 认成功；目标不在 → 失败；都不留 tmp。"""
        src = self.video()
        dst = http_covers.cover_path(src, 96)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(JPEG)
        denied = PermissionError(13, "拒绝访问")
        with mock.patch.object(http_covers.os, "replace", side_effect=denied):
            self.assertTrue(http_covers.save_cover(src, 96, JPEG))     # 别人刚放好
            self.assertEqual(self.leftovers(), [])
            dst.unlink()
            self.assertFalse(http_covers.save_cover(src, 96, JPEG))    # 目标确实没写成
            self.assertEqual(self.leftovers(), [])


class TestConcurrency(_TmpData):
    def test_only_one_ffmpeg_per_cover(self):
        src = self.video()
        calls = []
        gate = threading.Lock()

        def slow(_src, dst, _w):
            with gate:
                calls.append(1)
            time.sleep(0.05)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(JPEG)
            return True

        with mock.patch.object(http_covers, "_ffmpeg_frame", side_effect=slow):
            with ThreadPoolExecutor(max_workers=8) as pool:
                hits = list(pool.map(lambda _i: http_covers.cover_for(src, 96), range(8)))

        self.assertEqual(len(calls), 1, "同一张封面被抽了多次")
        self.assertTrue(all(h and h.read_bytes() == JPEG for h in hits))

    def test_two_widths_do_not_block_each_other(self):
        src = self.video()
        seen = []

        def fake(_src, dst, width):
            seen.append(width)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(JPEG)
            return True

        with mock.patch.object(http_covers, "_ffmpeg_frame", side_effect=fake):
            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(lambda w: http_covers.cover_for(src, w), (96, 320)))
        self.assertEqual(sorted(seen), [96, 320])

    def test_concurrent_posts_leave_one_valid_file(self):
        src = self.video()
        blobs = [b"\xff\xd8" + bytes([i]) * 32 for i in range(8)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            oks = list(pool.map(lambda b: http_covers.save_cover(src, 96, b), blobs))
        self.assertTrue(all(oks))
        final = http_covers.cover_path(src, 96).read_bytes()
        self.assertIn(final, blobs)
        self.assertEqual(self.leftovers(), [])


class TestCacheLifecycle(_TmpData):
    def test_deleted_cover_is_rebuilt(self):
        src = self.video()
        self.assertTrue(http_covers.save_cover(src, 96, JPEG))
        dst = http_covers.cover_path(src, 96)
        dst.unlink()
        with mock.patch.object(http_covers, "_ffmpeg_frame", return_value=False):
            self.assertIsNone(http_covers.cover_for(src, 96))
        self.assertTrue(http_covers.save_cover(src, 96, JPEG))
        self.assertTrue(dst.exists())

    def test_stale_key_does_not_overwrite_new_one(self):
        """源文件变了以后，旧缓存还在盘上但键不同——不能串到新文件身上。"""
        src = self.video()
        old_key = http_covers.cover_path(src, 96)
        self.assertTrue(http_covers.save_cover(src, 96, JPEG))
        src.write_bytes(b"\x01" * 4096)          # size 变 → 键变
        new_key = http_covers.cover_path(src, 96)
        self.assertNotEqual(old_key, new_key)
        self.assertTrue(old_key.exists())        # 旧文件留着（当前策略不清理）
        with mock.patch.object(http_covers, "_ffmpeg_frame", return_value=False):
            self.assertIsNone(http_covers.cover_for(src, 96))


if __name__ == "__main__":
    unittest.main()
