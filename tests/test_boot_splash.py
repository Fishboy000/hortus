"""boot_splash 的纯逻辑：前景色怎么挑，以及出问题时不许挡住启动。

窗口能不能真的画出来要 GUI 会话，由人工验收；这里锁的是两件事：
底色深就配浅字、底色浅就配深字，以及任何异常都只是「没有骨架」而不是崩溃。
"""

import unittest

from app.platform import boot_splash


class TestInk(unittest.TestCase):
    def test_dark_background_gets_light_text(self):
        self.assertEqual(boot_splash._ink("#2B2B2B"), boot_splash.DARK_INK,
                         "深底（默认加载底色 #2B2B2B）配浅字")

    def test_light_background_gets_dark_text(self):
        self.assertEqual(boot_splash._ink("#FFFFFF"), boot_splash.LIGHT_INK,
                         "浅底配深字，否则白底白字看不见")

    def test_mid_tone_stays_legible(self):
        for color in ("#808080", "#5A5A5A", "#C0C0C0"):
            self.assertIn(boot_splash._ink(color),
                          (boot_splash.DARK_INK, boot_splash.LIGHT_INK))

    def test_broken_color_falls_back(self):
        for bad in ("", "#12", "not-a-color", None, "#GGGGGG"):
            self.assertEqual(boot_splash._ink(bad), boot_splash.DARK_INK,
                             "配置写坏了也不该抛，退回浅字")


class _BadRoot:
    """update 会炸的假 root：模拟窗口已销毁。"""

    def update_idletasks(self):
        raise RuntimeError("窗口没了")

    def update(self):
        raise RuntimeError("窗口没了")


class TestShowHide(unittest.TestCase):
    def test_show_swallows_failure(self):
        self.assertIsNone(boot_splash.show(_BadRoot(), "#2B2B2B"),
                          "骨架画不出来返回 None，启动继续走")

    def test_hide_tolerates_none(self):
        boot_splash.hide(None)          # 不该抛

    def test_hide_tolerates_dead_label(self):
        class Dead:
            def destroy(self):
                raise RuntimeError("已经销毁过了")

        boot_splash.hide(Dead())        # 不该抛


if __name__ == "__main__":
    unittest.main()
