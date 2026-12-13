"""新块首帧导航晚一拍：什么时候等、什么时候立刻发、什么时候作废。

为什么等这一拍见 `app/platform/browser_nav.py` 顶部；这里只钉行为：
新建的那一块先不导航，老标签换页照发，同一标签后来的导航把没发的那次撤掉。
"""

import unittest

from app.platform.browser_nav import NAV_DELAY_MS
from tests.test_browser_tabs import START, make_tabs, run_nav


class TestFirstNavigation(unittest.TestCase):
    def setUp(self):
        self.tabs, self.host, self.made = make_tabs()

    def test_first_navigation_of_a_new_tab_waits_a_beat(self):
        self.tabs.ensure()
        self.tabs.open("https://a.b/", new=True)
        self.assertEqual(self.made[1].urls, [], "建块后先别导航，等注入落地")
        run_nav(self.host.root)
        self.assertEqual(self.made[1].urls, ["https://a.b/"])

    def test_old_tab_navigates_right_away(self):
        self.tabs.ensure()
        self.tabs.open("https://a.b/")
        self.assertEqual(self.made[0].urls, [START, "https://a.b/"], "老标签的桥早就在，不用等")

    def test_later_navigation_cancels_the_queued_one(self):
        self.tabs.ensure()
        self.tabs.open("https://a.b/", new=True)
        self.tabs.open("   ")                # 地址栏这一下更算数
        run_nav(self.host.root)
        self.assertEqual(self.made[1].urls, [START], "被顶掉的那次不该再发出去")

    def test_delay_is_the_constant_the_code_uses(self):
        self.assertEqual(NAV_DELAY_MS, 40)


if __name__ == "__main__":
    unittest.main()
