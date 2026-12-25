"""空壳文档不算「页面来了」：`about:blank` 与 `chrome-error://` 怎么处理。

2026-12-13 用户报「内置浏览器打不开页面就直接灰屏，什么显示都没有」：导航迟迟不
提交时文档停在 `about:blank`，`reportLoaded` 一报，宿主把它当首帧——收掉加载页、
把标签掀上来，露出来的只有 webview 的底色。另一头是导航失败后的
`chrome-error://chromewebdata/`：那是浏览器自己的错误页，该露，但地址栏与标签名
不能被写成这串内部地址。

2026-12-21 用户要做「我们软件的失败页」：`chrome-error://` 与超时空文档都不再
露原生错误页 / 起始页，统一切到 `web/browser-error.html`（原地址与原因在查询串里）；
失败页自身报上来的地址不能写进 `tab.url`，失败页自己加载失败时也不来回导航。
"""

import unittest
from urllib.parse import parse_qs, urlsplit

from app.platform.browser_url import (empty_page, error_page_base, error_page_url,
                                      is_error_page)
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


class TestErrorPageUrl(unittest.TestCase):
    """失败页地址：原地址与原因必须原样带回（含 & / ? / 中文）。"""

    def test_error_page_url_round_trips_the_target(self):
        target = "https://a.b/路径?x=1&y=2#锚"
        url = error_page_url(START, target, "timeout")
        self.assertTrue(url.startswith(error_page_base(START) + "?"))
        query = parse_qs(urlsplit(url).query)
        self.assertEqual(query["url"], [target])
        self.assertEqual(query["reason"], ["timeout"])
        self.assertTrue(is_error_page(url, START))

    def test_error_page_rule_needs_same_base(self):
        url = error_page_url(START, "https://a.b/", "failed")
        self.assertFalse(is_error_page(url, "http://127.0.0.1:9/start.html"))
        self.assertFalse(is_error_page(url, "http://127.0.0.1:8/sub/start.html"))
        self.assertFalse(is_error_page("https://a.b/", START))
        self.assertFalse(is_error_page("", START))
        self.assertFalse(is_error_page(url, ""))
        self.assertEqual(error_page_url("", "https://a.b/", "failed"), "")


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

    def test_error_page_goes_to_our_failure_page(self):
        """导航失败：切到内置失败页，地址栏停在她原本要去的页。"""
        tab = self.new_tab()
        self.tabs.loaded((tab.id, "chrome-error://chromewebdata/"))
        self.assertEqual(tab.url, "https://a.b/")
        self.assertEqual(self.tabs.loading.ids, set())
        self.assertEqual(tab.holder.lifted, 1)
        self.assertEqual(len(tab.web.urls), 2)
        failed = tab.web.urls[-1]
        self.assertTrue(failed.startswith(error_page_base(START) + "?"))
        query = parse_qs(urlsplit(failed).query)
        self.assertEqual(query["url"], ["https://a.b/"])
        self.assertEqual(query["reason"], ["failed"])
        self.assertEqual(tab.fails, 1)

    def test_failure_page_is_not_written_to_tab_url(self):
        """失败页自己也会上报地址：不能把内部地址写进地址栏 / 标签。"""
        tab = self.new_tab()
        self.tabs.loaded((tab.id, "chrome-error://chromewebdata/"))
        failed = tab.web.urls[-1]
        self.tabs.loaded((tab.id, failed))
        self.tabs.page((tab.id, failed))
        self.assertEqual(tab.url, "https://a.b/")
        self.assertEqual(tab.title, "无法打开页面")
        self.assertEqual(tab.fails, 1)

    def test_timeout_failure_page_also_marks_fails(self):
        """超时兜底直接 location.replace 到失败页（没走 fail）：失败页报到后也要记 fails。

        记上的意义：失败页上按刷新会重试原地址而不是刷新失败页自己；失败页自身
        再失败时也由同一份额度挡住循环。
        """
        tab = self.new_tab()
        failed = error_page_url(START, "https://a.b/", "timeout")
        self.tabs.loaded((tab.id, failed))
        self.assertEqual(tab.url, "https://a.b/")
        self.assertEqual(tab.fails, 1)
        self.tabs.nav("reload")
        self.assertEqual(tab.web.urls[-1], "https://a.b/")

    def test_failure_page_itself_failing_does_not_loop(self):
        """失败页自己加载失败（本地服务没了）：不再重切，交回原生错误页。"""
        tab = self.new_tab()
        self.tabs.loaded((tab.id, "chrome-error://chromewebdata/"))
        self.tabs.loaded((tab.id, "chrome-error://chromewebdata/"))
        self.assertEqual(len(tab.web.urls), 2)      # 原地址 + 一次失败页

    def test_retry_navigates_the_failed_url_again(self):
        """失败页「重试」：回到原地址重新导航，失败页额度重新算。"""
        tab = self.new_tab()
        self.tabs.loaded((tab.id, "chrome-error://chromewebdata/"))
        self.tabs.retry((tab.id, "https://a.b/"))
        self.assertEqual(tab.web.urls[-1], "https://a.b/")
        self.assertEqual(tab.fails, 0)
        self.assertEqual(self.tabs.loading.ids, set())

    def test_reload_on_failure_page_retries_the_target(self):
        """失败页上按刷新等于重试原地址，不会把失败页自己再刷一遍。"""
        tab = self.new_tab()
        self.tabs.loaded((tab.id, "chrome-error://chromewebdata/"))
        self.tabs.loaded((tab.id, tab.web.urls[-1]))
        self.tabs.nav("reload")
        self.assertEqual(tab.web.urls[-1], "https://a.b/")
        self.assertEqual(tab.web.webview.actions, [])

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
