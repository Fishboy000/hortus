"""加载页兜底重载：10 秒等不到 DOMContentLoaded，先重载一次再收。

来由是 2026-12-13 的 B 站首页：首屏画出来了，`reportLoaded` 始终没回来，页面停在
半初始化——下面没铺内容、懒加载没接上、滚轮也滚不动；重启后重开一个新标签就正常。
这里只钉三条规矩，不碰 Tk、不碰 WebView2：到点先重载、重载期间仍算加载中、第二次
才收加载页掀标签。逻辑本体在 `app/platform/browser_loading.py::Loading`。

Fake 与 `test_browser_tabs.py` 共用一份（那边贴着 600 行红线，多一组用例就得另起文件）。
"""

import unittest

from app.platform.browser_loading import LOAD_GUARD_MS, PROBE_MS
from tests.test_browser_tabs import START, make_tabs


class TestLoadingGuardReload(unittest.TestCase):
    def setUp(self):
        self.tabs, self.host, self.made = make_tabs()
        self.tabs.ensure()                       # 预热那块：停在起始页
        self.host.tab = "browser"

    def new_tab(self):
        self.tabs.open("https://a.b/", new=True)
        return self.tabs.current()

    def test_probe_is_armed_before_the_guard(self):
        """3 秒轻问与 10 秒兜底各排一条，先问后兜。"""
        self.new_tab()
        delays = [delay for delay, _ in self.host.root.jobs]
        self.assertIn(PROBE_MS, delays)
        self.assertIn(LOAD_GUARD_MS, delays)
        self.assertLess(PROBE_MS, LOAD_GUARD_MS)

    def test_probe_asks_a_ready_page_to_report_again(self):
        """页面已过 loading 就让它重发 reportLoaded——判断在页面里，不在宿主。"""
        new = self.new_tab()
        self.tabs.loading._probe(new.id)
        self.assertEqual(len(new.web.evals), 1)
        js = new.web.evals[0]
        self.assertIn("document.readyState !== 'loading'", js)
        self.assertIn("window.reportLoaded", js)
        self.assertIn("location.href", js)
        self.assertEqual(self.tabs.loading.ids, {new.id})   # 没回来之前仍算加载中

    def test_probe_rescue_leaves_a_trace(self):
        """探问之后才回来的，日志里能数出来——判断「早问」到底救不救得回来全靠它。"""
        new = self.new_tab()
        self.tabs.loading._probe(new.id)
        with self.assertLogs("app.platform.browser_loading", "INFO") as logs:
            self.tabs.loaded((new.id, "https://a.b/"))
        self.assertIn("早期探问", "\n".join(logs.output))

    def test_probe_is_silent_after_the_page_was_ready(self):
        new = self.new_tab()
        self.tabs.loaded((new.id, "https://a.b/"))
        self.tabs.loading._probe(new.id)
        # loaded 现在还会发一条壁纸可见性（media_reset），这里只盯探问本身
        self.assertEqual([js for js in new.web.evals if "reportLoaded" in js], [])

    def test_probe_is_silent_for_a_closed_tab(self):
        new = self.new_tab()
        self.tabs.loading.drop(new.id)
        self.tabs.loading._probe(new.id)
        self.assertEqual(new.web.evals, [])

    def test_guard_reloads_a_half_dead_tab_once(self):
        """兜底到点先重载：半截文档有机会自愈，加载态继续亮着、标签保持可见。"""
        new = self.new_tab()
        self.tabs.place()
        self.assertEqual(new.holder.lifted, 1)   # 加载期就掀着，不做不可见层
        self.tabs.loading._expire(new.id)
        self.assertEqual(new.web.webview.actions, ["reload"])
        self.assertEqual(self.tabs.loading.ids, {new.id})
        self.assertEqual(new.holder.lifted, 1)   # 重载期间仍算加载中，仍可见

    def test_guard_gives_up_after_one_reload(self):
        """重载也没救回来才收加载页——而且只重载这一次。"""
        new = self.new_tab()
        self.tabs.loading._expire(new.id)
        self.tabs.loading._expire(new.id)
        self.assertEqual(new.web.webview.actions, ["reload"])
        self.assertEqual(self.tabs.loading.ids, set())
        self.assertEqual(new.holder.lifted, 1)

    def test_reload_then_ready_ends_the_wait(self):
        """重载后正常报首帧：照常掀标签，重载额度也清掉。"""
        new = self.new_tab()
        self.tabs.loading._expire(new.id)
        self.tabs.loaded((new.id, "https://a.b/"))
        self.assertEqual(self.tabs.loading.ids, set())
        self.assertEqual(self.tabs.loading._reloads, {})
        self.assertEqual(new.holder.lifted, 1)

    def test_closed_tab_is_not_reloaded(self):
        """标签刚被关掉：重载不出去，兜底也不再排。"""
        new = self.new_tab()
        self.tabs.loading.drop(new.id)
        self.tabs.loading._expire(new.id)
        self.assertEqual(new.web.webview.actions, [])

    def test_gives_up_to_the_failure_page_when_still_blank(self):
        """两轮都没等到：收加载页之前让空文档去失败页，别留一块底色，也别静默回起始页。"""
        new = self.new_tab()
        with self.assertLogs("app.platform.browser_loading", "INFO") as logs:
            self.tabs.loading._expire(new.id)
            self.tabs.loading._expire(new.id)
        self.assertTrue(any("空文档去失败页" in line for line in logs.output))
        # 收尾阶段还会发一条壁纸可见性 eval，这里只数「换到失败页」那一条
        nav = [js for js in new.web.evals if "location.replace" in js]
        self.assertEqual(len(nav), 1)
        self.assertIn("browser-error.html", nav[0])
        self.assertIn("reason=timeout", nav[0])       # 原地址与原因都带上了
        self.assertIn("https%3A%2F%2Fa.b%2F", nav[0])

    def test_rescue_keeps_a_visible_but_textless_page(self):
        """PDF / canvas / 视频没有 innerText，但有可见画面；不能当成空壳换掉。"""
        new = self.new_tab()
        self.tabs.loading._expire(new.id)
        self.tabs.loading._expire(new.id)
        js = new.web.evals[0]
        self.assertIn("canvas", js)
        self.assertIn("video", js)
        self.assertIn("getBoundingClientRect", js)


class TestFirstFrameHealthLog(unittest.TestCase):
    """首帧体检：掀开 2.5 秒后页面自报一行，判据留给日志（不改任何行为）。

    2026-12-13 两次 B 站都是 `loaded` 按时回来、加载页正常收掉，页面却只剩骨架——
    加载链里看不出「报了就绪没水合」，只能让页面把视口 / dpr / 文档高 / 资源失败数报回。
    """

    def setUp(self):
        self.tabs, self.host, self.made = make_tabs()
        self.tabs.ensure()
        self.tab = self.tabs.current()

    def test_health_line_names_the_numbers(self):
        payload = ('{"w":1280,"h":620,"dpr":1.5,"sh":1937,'
                   '"ch":620,"rs":125,"bad":0}')
        with self.assertLogs("app.platform.browser_loading", "INFO") as logs:
            self.tabs.loading.health((self.tab.id, payload))
        line = logs.output[0]
        self.assertIn("首帧体检", line)
        self.assertIn("1280x620", line)
        self.assertIn("1937", line)

    def test_health_ignores_bad_json_and_closed_tabs(self):
        with self.assertNoLogs("app.platform.browser_loading", "INFO"):
            self.tabs.loading.health((self.tab.id, "不是 JSON"))
            self.tabs.loading.health((999, '{"sh":1}'))


if __name__ == "__main__":
    unittest.main()
