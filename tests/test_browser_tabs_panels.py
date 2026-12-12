"""浮层跟不跟标签走：切标签 / 开新标签 / 关标签时，把旧那层收掉。

从 `test_browser_tabs.py` 拆出（那个文件已到 600 行红线）。

两块面板（收藏夹 `bm_panel` / 收藏至 `fav_panel`）都画在**那一页**的网页里、绑的是
那一页的地址。留着不管就是悬空的：应用页那边的 `dlg` 已经复位，从旧面板点「完成 /
移除」会落到新标签的当前页上（删错一条收藏）；切回来它还会自己冒出来。

真窗口里的观感交给探针，这里只钉「什么时候 hide、hide 的是哪一块 webview」。
"""

import unittest

from tests.test_browser_tabs import make_tabs


class TestPanelsFollowTheTab(unittest.TestCase):
    """浮层绑页不绑窗口：换人就得收。"""

    def setUp(self):
        self.tabs, self.host, self.made = make_tabs()

    def test_switching_tabs_hides_the_panel_of_the_outgoing_page(self):
        self.tabs.ensure()
        self.tabs.open("https://a.b/", new=True)
        first, second = self.tabs.tabs
        self.tabs.fav_panel((True, "{}"))
        self.assertTrue(self.tabs.fav_on)
        self.assertIn("__gardenFav.open", second.web.evals[-1])

        self.tabs.pick(first.id)
        self.assertFalse(self.tabs.fav_on)
        self.assertIn("__gardenFav.close", second.web.evals[-1])

    def test_new_tab_hides_the_panel_of_the_previous_page(self):
        start = self.tabs.ensure()
        self.tabs.bm_panel((True, "{}"))
        self.assertTrue(self.tabs.bm_on)

        self.tabs.open("https://c.d/", new=True)
        self.assertFalse(self.tabs.bm_on)
        self.assertIn("__gardenBm.close", start.web.evals[-1])

    def test_closing_the_active_tab_forgets_the_panel(self):
        tab = self.tabs.ensure()
        self.tabs.fav_panel((True, "{}"))
        self.tabs.close(tab.id)
        self.assertFalse(self.tabs.fav_on)
        self.assertIn("__gardenFav.close", tab.web.evals[-1])

    def test_closing_another_tab_keeps_the_panel(self):
        """关的是别人：当前页那层跟它没关系，不许跟着收。"""
        self.tabs.ensure()
        self.tabs.open("https://a.b/", new=True)
        first, second = self.tabs.tabs
        self.tabs.fav_panel((True, "{}"))
        self.tabs.close(first.id)
        self.assertTrue(self.tabs.fav_on)
        self.assertNotIn("__gardenFav.close", second.web.evals[-1])


if __name__ == "__main__":
    unittest.main()
