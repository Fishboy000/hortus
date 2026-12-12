"""隐藏浏览器层的尾随补铺：窗口尺寸停稳后只 place 一次，拖动缩放途中不逐帧重铺。

复用 test_browser_tabs 的假宿主与假工厂，不起 GUI。
"""

import unittest

from tests.test_browser_tabs import make_tabs


class TestScheduledLayout(unittest.TestCase):
    def setUp(self):
        self.tabs, self.host, self.made = make_tabs()
        self.tabs.ensure()

    def test_schedule_coalesces_to_one_trailing_place(self):
        self.tabs.schedule_refresh()
        first = self.tabs._layout_job
        self.tabs.schedule_refresh()
        self.assertEqual(self.host.root.cancelled, [first])
        self.assertEqual(self.host.root.jobs[-1][0], 160)
        self.host.root.jobs[-1][1]()
        holder = self.tabs.tabs[0].holder
        self.assertIsNotNone(holder.placed)
        self.assertEqual(holder.lifted, 0)       # 隐藏时只铺不抬起

    def test_cancel_refresh_drops_the_timer(self):
        self.tabs.schedule_refresh()
        job = self.tabs._layout_job
        self.tabs.cancel_refresh()
        self.assertEqual(self.host.root.cancelled, [job])
        self.assertIsNone(self.tabs._layout_job)
