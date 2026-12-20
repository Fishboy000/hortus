"""壁纸视频的转码口径：什么时候该转、转成什么样。"""

from __future__ import annotations

import unittest

from app.core import wallpaper_video as wv


def _probe(**extra) -> dict:
    base = {"codec": "h264", "width": 1920, "height": 1080,
            "kbps": 3000, "duration": 30.0}
    base.update(extra)
    return base


class TestShouldShrink(unittest.TestCase):
    def test_4k母版要缩到1080p(self) -> None:
        need, why = wv.should_shrink(_probe(width=4000, height=2250, kbps=43900))
        self.assertTrue(need)
        self.assertIn("4000×2250", why)
        self.assertIn("1920", why)

    def test_1080p_h264_正常码率不动(self) -> None:
        need, why = wv.should_shrink(_probe())
        self.assertFalse(need)
        self.assertIn("不用动", why)

    def test_1080p_但码率过高也要压(self) -> None:
        need, why = wv.should_shrink(_probe(kbps=8000))
        self.assertTrue(need)
        self.assertIn("8000", why)

    def test_非h264统一转码(self) -> None:
        for codec in ("hevc", "vp9", "av1"):
            with self.subTest(codec=codec):
                need, why = wv.should_shrink(_probe(codec=codec))
                self.assertTrue(need)
                self.assertIn(codec, why)

    def test_探测不到信息就不碰(self) -> None:
        for probe in ({}, {"codec": "h264"}, {"codec": "", "width": 3840}):
            with self.subTest(probe=probe):
                need, _ = wv.should_shrink(probe)
                self.assertFalse(need)

    def test_竖屏按长边判断(self) -> None:
        need, _ = wv.should_shrink(_probe(width=1080, height=2560))
        self.assertTrue(need)


class TestEncodeCmd(unittest.TestCase):
    def test_基本参数(self) -> None:
        cmd = wv.encode_cmd("ffmpeg", "src.mp4", "out.mp4", 3840)
        joined = " ".join(cmd)
        self.assertIn("libx264", joined)
        self.assertIn("-crf 23", joined)
        self.assertIn("-maxrate 4000k", joined)
        self.assertIn("-bufsize 8000k", joined)
        self.assertIn("-an", cmd)                    # 壁纸静音，音频整条丢掉
        self.assertIn("-pix_fmt yuv420p", joined)
        self.assertIn("-movflags +faststart", joined)
        self.assertEqual(cmd[-1], "out.mp4")
        self.assertIn("-progress pipe:1", joined)    # 有输出才杀得掉超时

    def test_超长边才拼缩放且取偶数(self) -> None:
        cmd = wv.encode_cmd("ffmpeg", "a.mp4", "b.mp4", 3840)
        vf = cmd[cmd.index("-vf") + 1]
        self.assertIn("min(iw,1920)", vf)
        self.assertIn("2*trunc", vf)                 # 宽高都落在偶数上
        self.assertNotIn("-vf", wv.encode_cmd("ffmpeg", "a.mp4", "b.mp4", 1920))


if __name__ == "__main__":
    unittest.main()