# -*- coding: utf-8 -*-
"""压缩档位：纯口径三档参数、预估比例，以及接口层把档位透传到 service。

为什么单独一个文件：test_media_compress.py 已经贴着 600 行红线，
新口径的用例放进去会直接顶破；这里只放「档位」相关的纯函数与接口校验。
"""

from __future__ import annotations

import unittest
from pathlib import Path

from app.core import media_compress as mc

class TestModes(unittest.TestCase):
    """档位：默认档必须与 0.2.x 老口径完全一致，其余档只改参数不改判断逻辑。"""

    def test_table_keys_and_fallback(self):
        self.assertEqual(set(mc.MODES), {"quality", "balanced", "small"})
        self.assertEqual(mc.DEFAULT_MODE, "quality")
        self.assertEqual(mc.mode_of(None).key, "quality")
        self.assertEqual(mc.mode_of("").key, "quality")
        self.assertEqual(mc.mode_of("nope").key, "quality")       # 旧前端传空/乱值不炸
        self.assertEqual(mc.mode_of(" SMALL ").key, "small")      # 大小写与空格都容错

    def test_quality_mode_matches_legacy_params(self):
        """默认档 == 老常量，保证升级后老用户看到的压缩结果不变。"""
        q = mc.MODES["quality"]
        self.assertEqual(q.crf, mc.VIDEO_CRF)
        self.assertEqual(q.cap, mc.VIDEO_CAP_RATIO)
        self.assertEqual(q.long_edge, 0)
        self.assertEqual(q.jpeg, mc.JPEG_QUALITY)
        self.assertEqual(q.webp, mc.WEBP_QUALITY)

    def test_video_cmd_per_mode(self):
        quality = mc.video_cmd("ffmpeg", Path("a.avi"), Path("b.tmp"), 24348)
        self.assertEqual(quality[quality.index("-crf") + 1], "18")
        self.assertEqual(quality[quality.index("-maxrate") + 1], "14608k")
        self.assertEqual(quality[quality.index("-b:a") + 1], "128k")
        self.assertNotIn("-vf", quality)                           # 默认档绝不缩放

        balanced = mc.video_cmd("ffmpeg", Path("a.avi"), Path("b.tmp"), 24348,
                                "balanced")
        self.assertEqual(balanced[balanced.index("-crf") + 1], "22")
        self.assertEqual(balanced[balanced.index("-maxrate") + 1], "10956k")
        self.assertEqual(balanced[balanced.index("-b:a") + 1], "96k")

        small = mc.video_cmd("ffmpeg", Path("a.avi"), Path("b.tmp"), 24348,
                             "small", 3840)
        self.assertEqual(small[small.index("-crf") + 1], "26")
        self.assertEqual(small[small.index("-maxrate") + 1], "7304k")
        self.assertIn("min(iw,1920)", small[small.index("-vf") + 1])

    def test_scale_filter_only_for_oversize_in_small_mode(self):
        self.assertEqual(mc.scale_filter(mc.mode_of("quality"), 3840), "")
        self.assertEqual(mc.scale_filter(mc.mode_of("balanced"), 3840), "")
        self.assertEqual(mc.scale_filter(mc.mode_of("small"), 1280), "")   # 没超长边不动
        self.assertEqual(mc.scale_filter(mc.mode_of("small"), 0), "")      # 探测拿不到尺寸
        expr = mc.scale_filter(mc.mode_of("small"), 3840)
        self.assertIn("2*trunc(", expr)                            # 宽高取偶数
        self.assertIn("-2", expr)                                  # 另一边自动等比

    def test_ratio_for_mode_and_scaling(self):
        fourk = {"codec": "h264", "kbps": 44000, "width": 3840, "height": 2160}
        # 高码率按 maxrate 上限估：0.60/0.45/0.30 再算 2% 音频税
        self.assertEqual(mc.ratio_for("video", fourk, "quality"), 0.62)
        self.assertEqual(mc.ratio_for("video", fourk, "balanced"), 0.47)
        # 体积优先 + 4K：缩放只给 60% 信用，0.32 × (0.6 + 0.4×0.25) = 0.224
        self.assertEqual(mc.ratio_for("video", fourk, "small"), 0.224)
        hd = {"codec": "h264", "kbps": 44000, "width": 1920, "height": 1080}
        self.assertEqual(mc.ratio_for("video", hd, "small"), 0.32)   # 1080p 不用缩
        lo = {"codec": "h264", "kbps": 2000, "width": 1920, "height": 1080}
        self.assertEqual(mc.ratio_for("video", lo, "quality"), 0.75)  # 低码率不受上限约束
        self.assertEqual(mc.ratio_for("image", {}, "small"), 0.2)
        self.assertEqual(mc.ratio_for("image", {}, "quality"), 0.35)

    def test_recommend_small_mode_passes_low_bitrate_4k(self):
        """2 Mbps 的 4K：画质优先档重编码会变大，体积优先档砍像素，值得做。"""
        fourk = {"codec": "h264", "kbps": 2000, "width": 3840, "height": 2160}
        skip, why = mc.recommend("video", 100 << 20, fourk, "quality")
        self.assertFalse(skip)
        self.assertIn("重编码会变大", why)
        worth, why = mc.recommend("video", 100 << 20, fourk, "small")
        self.assertTrue(worth)
        self.assertIn("1920", why)

class _FakeJobs:
    def __init__(self):
        self.scan_args = None
        self.compress_args = None

    def start_scan(self, force=False, entries=None, mode="quality"):
        self.scan_args = {"force": force, "entries": len(entries or []), "mode": mode}
        return {"job_id": "job_scan"}

    def start_compress(self, att_id, replace=False, mode="quality"):
        self.compress_args = {"id": att_id, "replace": replace, "mode": mode}
        return {"job_id": "job_one"}


class _FakeAtts:
    def refresh(self):
        pass

    def entries(self):
        return [{"id": "att_a", "name": "a.mp4"}]

    def file_for(self, ref):
        return (Path("a.mp4"), "ok")


class TestHandlers(unittest.TestCase):
    """接口层只做校验与转发：档位必须原样落到 service，认不出的值在边界就归一。"""

    def setUp(self):
        from app.api.handlers.media_compress import MediaCompressApi

        self.seen = {}
        outer = self

        class Probe:
            attachments = _FakeAtts()

            def scan(self, opts):
                outer.seen["scan"] = opts
                return {}

            def detail(self, att_id, mode):
                outer.seen["detail"] = (att_id, mode)
                return {}

        class Compress:
            def compress(self, att_id, replace=False, mode="quality"):
                outer.seen["compress"] = (att_id, replace, mode)
                return {}

        self.jobs = _FakeJobs()
        self.api = MediaCompressApi(Probe(), Compress())
        self.api.bind_jobs(self.jobs)

    def test_mode_is_forwarded(self):
        self.api.scan({"mode": "small"})
        self.assertEqual(self.seen["scan"].mode, "small")
        self.api.scan_start({"force": True, "mode": "balanced"})
        self.assertEqual(self.jobs.scan_args["mode"], "balanced")
        self.assertTrue(self.jobs.scan_args["force"])
        self.api.detail({"id": "att_a", "mode": "small"})
        self.assertEqual(self.seen["detail"], ("att_a", "small"))
        self.api.run({"id": "att_a", "replace": True, "mode": "small"})
        self.assertEqual(self.seen["compress"], ("att_a", True, "small"))
        self.api.compress_start({"id": "att_a", "mode": "balanced"})
        self.assertEqual(self.jobs.compress_args["mode"], "balanced")

    def test_missing_or_bogus_mode_falls_back(self):
        self.api.scan({})                                   # 老调用方不带 mode
        self.assertEqual(self.seen["scan"].mode, "quality")
        self.api.scan({"mode": "超大杯"})                    # 乱值不许打到 service
        self.assertEqual(self.seen["scan"].mode, "quality")
        payload = self.api.compress_start({"id": "att_a", "mode": "SMALL"})
        self.assertTrue(payload["ok"], payload)
        self.assertEqual(self.jobs.compress_args["mode"], "small")


if __name__ == "__main__":
    unittest.main()
