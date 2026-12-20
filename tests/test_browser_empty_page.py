"""空壳文档不算「页面来了」：`about:blank` 与 `chrome-error://` 怎么处理。

2026-12-13 用户报「内置浏览器打不开页面就直接灰屏，什么显示都没有」：导航迟迟不
提交时文档停在 `about:blank`，`reportLoaded` 一报，宿主把它当首帧——收掉加载页、
把标签掀上来，露出来的只有 webview 的底色。另一头是导航失败后的
`chrome-error://chromewebdata/`：那是浏览器自己的错误页，该露，但地址栏与标签名
不能被写成这串内部地址。

规矩：空壳地址既不进 `tab.url`，也不算加载完成；`about:blank` 继续等真正的页面，
`chrome-error://` 放行让用户看见错误页，收尾时仍空的话回起始页（见
`browser_loading._rescue`）。
"""

import unittest

from app.platform.browser_url import empty_page
from tests.test_browser_tabs import START, make_tabs, run_nav


class TestEmptyPageRule(unittest.TestCase):
    """地址这一层的判据：哪些地址永远不算一页。"""

    def test_shell_urls_are_empty(self):
        for url in ("", "   ", "about:blank", "about:BLANK",
                    "chrome-error://chromewebdata/"):
            self.assertTrue(empty_page(url), url)

    def test_real_pages_are_not_empty(self):
        for url in (START, "https://a.b/", "file:///C:/x.html",
                    "data:text/html,<p>x</p>"):
            self.assertFalse(empty_page(url), url)


class TestShellDocumentsInTabs(unittest.TestCase):
    """宿主这一层的动作：报空壳文档时别掀标签、别改地址。"""

    def setUp(self):
        self.tabs, self.host, self.made = make_tabs()
        self.tabs.ensure()                     # 预热那块：停在起始页
        self.host.tab = "browser"

    def new_tab(self, url="https://a.b/"):
        self.tabs.open(url, new=True)
        tab = self.tabs.current()
        run_nav(self.host.root)                # 首帧导航晚一拍，先把它发出去
        return tab

    def test_about_blank_does_not_end_the_wait(self):
        """`about:blank` 不是首帧：加载态不收、不改地址；标签本身在加载期就掀着。"""
        tab = self.new_tab()
        self.tabs.place()
        self.assertEqual(tab.holder.lifted, 1)      # 加载期不压底下
        self.tabs.loaded((tab.id, "about:blank"))
        self.assertEqual(tab.url, "https://a.b/")
        self.assertEqual(self.tabs.loading.ids, {tab.id})

    def test_error_page_is_shown_with_the_old_address(self):
        """导航失败：错误页照露，但地址栏停在她原本要去的页。"""
        tab = self.new_tab()
        self.tabs.loaded((tab.id, "chrome-error://chromewebdata/"))
        self.assertEqual(tab.url, "https://a.b/")
        self.assertEqual(self.tabs.loading.ids, set())
        self.assertEqual(tab.holder.lifted, 1)

    def test_url_report_ignores_shell_urls(self):
        """`reportUrl` 也会把错误页地址报上来——同样不能写进 `tab.url`。"""
        tab = self.new_tab()
        self.tabs.page((tab.id, "chrome-error://chromewebdata/"))
        self.assertEqual(tab.url, "https://a.b/")

    def test_open_about_blank_lands_on_the_start_page(self):
        """地址栏里敲 about:blank：直接当起始页，不开一块空壳。"""
        self.tabs.open("about:blank", new=True)
        tab = self.tabs.current()
        self.assertEqual(tab.url, "")
        run_nav(self.host.root)
        self.assertEqual(self.made[-1].urls, [START])


if __name__ == "__main__":
    unittest.main()
