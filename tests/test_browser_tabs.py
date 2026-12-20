"""浏览器多标签的纯逻辑单测：标签增删切换、地址/标题归属、推给前端的状态。

不起 GUI：BrowserTabs 注入假 WebView 工厂（真 _build 要 Tk + WebView2），
只验标签集合的规矩——切走只藏不拆、关掉才销毁、关到零补起始页、满了明说。
真窗口里「切回来还在原页」「_blank 开新标签」由 tools/_tabs_probe.py 说话。
"""

import unittest

from app.platform.browser_nav import NAV_DELAY_MS
from app.platform.browser_tabs import MAX_TABS, BrowserTabs
from app.platform.browser_url import tab_label

class TestTabLabel(unittest.TestCase):
    """文档标题还没到时的标签兜底名：别把整条网址糊在标签上。"""

    def test_empty_is_new_tab(self):
        for text in ("", "   ", None):
            self.assertEqual(tab_label(text), "新标签页")

    def test_host_only(self):
        self.assertEqual(tab_label("https://example.com/a/b?c=1"), "example.com")
        self.assertEqual(tab_label("https://example.com"), "example.com")

    def test_local_file_tails(self):
        self.assertEqual(tab_label("file:///C:/tmp/x.html"), "x.html")
        # UNC 共享路径按文件名收尾，不能显示成共享主机名
        self.assertEqual(tab_label("file://server/share/x.html"), "x.html")
        self.assertEqual(tab_label("file:///C:/tmp/%E6%A0%B7%E4%BE%8B.html"), "样例.html")


class FakeHolder:
    """Tk 容器的形状：只记 place / place_forget / lift / lower / destroy 被怎么调。"""

    def __init__(self):
        self.placed = None
        self.lifted = 0
        self.lowered = 0
        self.destroyed = 0

    def place(self, **kw):
        self.placed = kw

    def place_forget(self):
        self.placed = None

    def lift(self):
        self.lifted += 1

    def lower(self):
        self.lowered += 1

    def destroy(self):
        self.destroyed += 1


class FakeLib:
    def __init__(self):
        self.actions = []
        self.destroyed = 0

    def go_back(self):
        self.actions.append("back")

    def go_forward(self):
        self.actions.append("forward")

    def reload(self):
        self.actions.append("reload")

    def stop(self):
        self.actions.append("stop")

    def destroy(self):
        self.destroyed += 1


class FakeWeb:
    def __init__(self):
        self.webview = FakeLib()
        self.urls = []
        self.evals = []

    def navigate(self, url):
        self.urls.append(url)

    def eval(self, js):
        self.evals.append(js)


class FakeRoot:
    def __init__(self):
        self.jobs = []
        self.cancelled = []

    def winfo_width(self):
        return 1200

    def winfo_height(self):
        return 800

    def after(self, delay, fn):
        self.jobs.append((delay, fn))
        return len(self.jobs)

    def after_cancel(self, job):
        self.cancelled.append(job)

    def bind(self, sequence, fn, add=None):
        pass


class FakeAppWeb:
    def __init__(self):
        self.calls = []

    def eval(self, js):
        self.calls.append(js)


class FakeHost:
    """BrowserTabs 要宿主的那几样东西，一样都不真起。"""

    def __init__(self, start):
        self.start = start
        self.root = FakeRoot()
        self.scale = 1.0
        self.top_css = 100.0
        self.app_web = FakeAppWeb()
        self.shown = []
        self.tab = "edit"

    def show_tab(self, tab):
        self.shown.append(tab)


START = "http://127.0.0.1:8/start.html"


def make_tabs():
    """注入假工厂：真 _build 要 Tk + WebView2，这里只验标签集合的规矩。"""
    from app.platform.browser_tabs import Tab

    host = FakeHost(START)
    made = []

    def factory():
        web = FakeWeb()
        made.append(web)
        return Tab(len(made), FakeHolder(), web)

    return BrowserTabs(host, factory), host, made


def run_nav(root):
    """跑掉「晚一拍」的首帧导航（见 `browser_tabs.NAV_DELAY_MS`）。

    只挑这一档的定时器：兜底链（探问 / 重载）另有专门用例，别在这里顺带触发。
    """
    for index, (delay, fn) in enumerate(list(root.jobs), start=1):
        if delay == NAV_DELAY_MS and index not in root.cancelled:
            fn()


class TestBrowserTabs(unittest.TestCase):
    """一个标签一块 WebView2：切走只藏、关掉才拆，地址与标题各算各的。"""

    def setUp(self):
        self.tabs, self.host, self.made = make_tabs()

    def test_ensure_creates_one_start_tab(self):
        first = self.tabs.ensure()
        self.assertEqual(len(self.tabs.tabs), 1)
        self.assertEqual(self.made[0].urls, [START])
        self.assertIs(self.tabs.ensure(), first)
        self.assertEqual(len(self.made), 1)

    def test_open_reuses_current_tab(self):
        self.tabs.ensure()
        self.tabs.open("example.com")
        self.assertEqual(len(self.tabs.tabs), 1)
        self.assertEqual(self.made[0].urls, [START, "https://example.com"])
        self.assertEqual(self.tabs.current().url, "https://example.com")
        self.assertEqual(self.host.shown, ["browser"])

    def test_new_tab_does_not_touch_the_old_one(self):
        self.tabs.ensure()
        self.tabs.open("https://a.b/")
        self.tabs.open("https://c.d/", new=True)
        run_nav(self.host.root)
        self.assertEqual(len(self.tabs.tabs), 2)
        self.assertEqual(self.made[0].urls, [START, "https://a.b/"])
        self.assertEqual(self.made[1].urls, ["https://c.d/"])
        self.assertEqual(self.tabs.active, self.tabs.tabs[1].id)

    def test_popup_opens_a_new_tab(self):
        self.tabs.ensure()
        self.tabs.popup("https://a.b/x")
        run_nav(self.host.root)
        self.assertEqual(len(self.tabs.tabs), 2)
        self.assertEqual(self.made[1].urls, ["https://a.b/x"])

    def test_empty_popup_is_ignored(self):
        self.tabs.ensure()
        self.tabs.popup("")
        self.assertEqual(len(self.tabs.tabs), 1)

    def test_cap_refuses_and_says_so(self):
        for _ in range(MAX_TABS):
            self.tabs.open("https://a.b/", new=True)
        self.assertEqual(len(self.tabs.tabs), MAX_TABS)
        self.tabs.open("https://b.c/", new=True)
        self.assertEqual(len(self.tabs.tabs), MAX_TABS)
        run_nav(self.host.root)
        self.assertIn(str(MAX_TABS), self.tabs.notice)
        self.assertEqual(self.made[-1].urls, ["https://a.b/"])

    def test_pick_places_only_the_active_tab(self):
        self.tabs.ensure()
        self.tabs.open("https://a.b/", new=True)
        first, second = self.tabs.tabs
        self.tabs.loaded((second.id, "https://a.b/"))   # 加载完收掉加载页
        self.tabs.place()
        self.assertIsNotNone(second.holder.placed)
        self.assertIsNone(first.holder.placed)
        self.tabs.pick(first.id)
        self.assertEqual(self.tabs.active, first.id)
        self.assertIsNotNone(first.holder.placed)
        self.assertIsNone(second.holder.placed)

    def test_prewarm_builds_a_hidden_start_tab(self):
        self.tabs.prewarm()
        self.assertEqual(len(self.tabs.tabs), 1)
        self.assertEqual(self.made[0].urls, [START])
        tab = self.tabs.tabs[0]
        self.assertIsNotNone(tab.holder.placed)      # 铺成真实几何它才会真画首帧
        self.assertEqual(tab.holder.lifted, 0)       # 但没掀起来
        self.assertEqual(tab.holder.lowered, 1)

    def test_prewarm_skips_when_already_open(self):
        self.tabs.prewarm()
        self.tabs.prewarm()
        self.assertEqual(len(self.made), 1)

    def test_prewarm_skips_when_browser_is_the_shown_tab(self):
        self.host.tab = "browser"
        self.tabs.prewarm()
        self.assertEqual(self.tabs.tabs, [])

    def test_prewarm_needs_the_start_url(self):
        self.host.start = ""
        self.tabs.prewarm()
        self.assertEqual(self.tabs.tabs, [])

    def test_refresh_keeps_the_warm_tab_under_the_app_page(self):
        self.tabs.prewarm()
        tab = self.tabs.tabs[0]
        self.host.top_css = 220.0
        self.tabs.refresh()
        self.assertEqual(tab.holder.placed["y"], 220)
        self.assertEqual(tab.holder.lifted, 0)

    def test_refresh_lifts_once_the_browser_is_shown(self):
        self.tabs.prewarm()
        tab = self.tabs.tabs[0]
        self.host.tab = "browser"
        self.tabs.refresh()
        self.assertEqual(tab.holder.lifted, 1)

    def test_overlay_keeps_the_browser_under_the_app_page(self):
        """设置 / 助手抽屉是页面 DOM，浏览器层不压下去就永远盖着它们。"""
        tab = self.tabs.ensure()
        self.host.tab = "browser"
        self.tabs.set_overlay(True)
        self.assertIsNotNone(tab.holder.placed)      # 几何照旧铺着，不拆不藏
        self.assertEqual(tab.holder.lifted, 0)
        self.assertEqual(tab.holder.lowered, 1)

    def test_overlay_release_lifts_the_browser_back(self):
        tab = self.tabs.ensure()
        self.host.tab = "browser"
        self.tabs.set_overlay(True)
        self.tabs.set_overlay(False)
        self.assertEqual(tab.holder.lifted, 1)
        self.assertIsNotNone(tab.holder.placed)

    def test_overlay_does_not_wake_up_a_hidden_tab(self):
        """浏览器标签没亮着时浮层开关不该顺手把它掀上来。"""
        self.tabs.prewarm()
        tab = self.tabs.tabs[0]
        self.tabs.set_overlay(True)
        self.tabs.set_overlay(False)
        self.assertEqual(tab.holder.lifted, 0)

    def test_dock_keeps_page_beside_gardener_drawer(self):
        """助手抽屉是让位不是压下去：网页缩到左侧，仍然盖在应用页之上。"""
        tab = self.tabs.ensure()
        self.host.tab = "browser"
        self.tabs.set_overlay(True)
        self.tabs.set_dock((True, 404))
        self.assertEqual(tab.holder.placed["x"], 0)
        self.assertEqual(tab.holder.placed["width"], 1200 - 404)
        self.assertEqual(tab.holder.lifted, 1)      # overlay 压过一次，dock 又掀回来
        self.assertEqual(tab.holder.lowered, 1)

    def test_dock_release_restores_full_width(self):
        tab = self.tabs.ensure()
        self.host.tab = "browser"
        self.tabs.set_dock((True, 404))
        self.tabs.set_dock((False, 0))
        self.assertEqual(tab.holder.placed["width"], 1200)
        self.assertEqual(self.tabs.dock, 0.0)

    def test_dock_always_leaves_a_usable_page(self):
        """抽屉不可能比窗口还宽：再宽也至少给网页留 360 CSS px。"""
        tab = self.tabs.ensure()
        self.host.tab = "browser"
        self.tabs.set_dock(5000)
        self.assertGreaterEqual(tab.holder.placed["width"], 360)

    def test_dock_does_not_wake_up_a_hidden_tab(self):
        self.tabs.prewarm()
        tab = self.tabs.tabs[0]
        self.tabs.set_dock((True, 404))
        self.assertEqual(tab.holder.lifted, 0)

    def test_pick_unknown_or_same_is_quiet(self):
        tab = self.tabs.ensure()
        self.tabs.pick(tab.id)
        self.tabs.pick(9999)
        self.tabs.pick("not-an-id")
        self.assertEqual(self.tabs.active, tab.id)
        self.assertEqual(len(self.tabs.tabs), 1)

    def test_close_destroys_web_and_holder(self):
        self.tabs.ensure()
        self.tabs.open("https://a.b/", new=True)
        gone = self.tabs.tabs[0]
        self.tabs.close(gone.id)
        self.assertEqual(len(self.tabs.tabs), 1)
        self.assertEqual(gone.web.webview.destroyed, 1)
        self.assertEqual(gone.holder.destroyed, 1)
        self.assertIsNone(gone.holder.placed)

    def test_close_active_takes_the_right_neighbour(self):
        for _ in range(3):
            self.tabs.open("https://a.b/", new=True)
        a, b, c = self.tabs.tabs
        self.tabs.pick(b.id)
        self.tabs.close(b.id)
        self.assertEqual(self.tabs.active, c.id)

    def test_close_last_of_many_takes_the_left_one(self):
        for _ in range(3):
            self.tabs.open("https://a.b/", new=True)
        a, b, c = self.tabs.tabs
        self.tabs.close(c.id)
        self.assertEqual(self.tabs.active, b.id)

    def test_close_final_tab_spawns_a_fresh_start_page(self):
        tab = self.tabs.ensure()
        self.tabs.close(tab.id)
        self.assertEqual(len(self.tabs.tabs), 1)
        self.assertEqual(len(self.made), 2)
        self.assertEqual(self.made[1].urls, [START])
        self.assertEqual(self.tabs.current().url, "")

    def test_close_unknown_is_quiet(self):
        self.tabs.ensure()
        self.tabs.close(4242)
        self.assertEqual(len(self.tabs.tabs), 1)
        self.assertEqual(self.made[0].webview.destroyed, 0)

    def test_page_and_title_are_per_tab(self):
        self.tabs.ensure()
        self.tabs.open("https://a.b/", new=True)
        first, second = self.tabs.tabs
        self.tabs.page((first.id, "https://z.z/"))
        self.tabs.set_title((first.id, "  某页  "))
        self.tabs.set_title((second.id, ""))
        self.assertEqual(first.url, "https://z.z/")
        self.assertEqual(first.title, "某页")
        self.assertEqual(second.title, "")
        self.assertEqual(second.url, "https://a.b/")

    def test_reports_for_a_closed_tab_are_dropped(self):
        tab = self.tabs.ensure()
        self.tabs.close(tab.id)
        self.tabs.page((tab.id, "https://late.example/"))
        self.tabs.set_title((tab.id, "迟到的标题"))
        self.assertEqual(self.tabs.current().url, "")
        self.assertEqual(self.tabs.current().title, "")

    def test_start_page_url_displays_empty(self):
        self.tabs.ensure()
        self.tabs.page((self.tabs.active, START))
        self.assertEqual(self.tabs.current().url, "")

    def test_nav_acts_on_current_tab_only(self):
        self.tabs.ensure()
        self.tabs.open("https://a.b/", new=True)
        self.tabs.nav("back")
        self.tabs.nav("reload")
        self.tabs.nav("nope")
        self.assertEqual(self.made[0].webview.actions, [])
        self.assertEqual(self.made[1].webview.actions, ["back", "reload"])

    def test_nav_without_tabs_is_quiet(self):
        self.tabs.nav("back")
        self.assertEqual(self.made, [])

    def test_command_dispatches_the_three_clicks(self):
        self.tabs.ensure()
        self.tabs.command(("new", 0))
        self.assertEqual(len(self.tabs.tabs), 2)
        first = self.tabs.tabs[0]
        self.tabs.command(("pick", first.id))
        self.assertEqual(self.tabs.active, first.id)
        self.tabs.command(("close", first.id))
        self.assertEqual(len(self.tabs.tabs), 1)

    def test_hide_forgets_every_holder(self):
        self.tabs.ensure()
        self.tabs.open("https://a.b/", new=True)
        self.tabs.place()
        self.tabs.hide()
        self.assertTrue(all(t.holder.placed is None for t in self.tabs.tabs))
        self.assertEqual(len(self.tabs.tabs), 2)      # 藏不等于拆

    def test_destroy_tears_down_all(self):
        self.tabs.ensure()
        self.tabs.open("https://a.b/", new=True)
        webs = list(self.made)
        self.tabs.destroy()
        self.assertEqual(self.tabs.tabs, [])
        self.assertTrue(all(w.webview.destroyed == 1 for w in webs))


class TestBrowserTabsSync(unittest.TestCase):
    """推给前端的那份状态：变了才 eval，标签名有兜底，提示只发一次。"""

    def setUp(self):
        self.tabs, self.host, self.made = make_tabs()

    def rendered(self):
        # 只看状态推送；建块前那句「亮加载页」是另一条 eval，不算同步
        return [call for call in self.host.app_web.calls
                if "browsertabs.render" in call]

    def test_sync_dedupes(self):
        self.tabs.open("https://example.com/")
        self.tabs.sync()
        self.tabs.sync()
        self.assertEqual(len(self.rendered()), 1)
        self.tabs.set_title((self.tabs.active, "新标题"))
        self.tabs.sync()
        self.assertEqual(len(self.rendered()), 2)

    def test_start_tab_is_named_new_tab(self):
        self.tabs.ensure()
        self.tabs.set_title((self.tabs.active, "起始页 · Hortus"))
        self.tabs.sync()
        self.assertIn('"name": "新标签页"', self.rendered()[-1])

    def test_title_wins_over_url_fallback(self):
        self.tabs.open("https://example.com/a")
        self.tabs.sync()
        self.assertIn('"name": "example.com"', self.rendered()[-1])
        self.tabs.set_title((self.tabs.active, "真实标题"))
        self.tabs.sync()
        self.assertIn('"name": "真实标题"', self.rendered()[-1])

    def test_notice_is_pushed_once(self):
        for _ in range(MAX_TABS):
            self.tabs.open("https://a.b/", new=True)
        self.tabs.sync()
        self.tabs.open("https://b.c/", new=True)      # 满了，被拒
        self.tabs.sync()
        self.assertIn("已满", self.rendered()[-1])
        self.tabs.sync()                              # 清空后的状态再推一次
        self.assertNotIn("已满", self.rendered()[-1])
        count = len(self.rendered())
        self.tabs.sync()                              # 没变就不推了
        self.assertEqual(len(self.rendered()), count)

    def test_full_flag_follows_the_cap(self):
        self.tabs.ensure()
        self.tabs.sync()
        self.assertIn('"full": false', self.rendered()[-1])
        while len(self.tabs.tabs) < MAX_TABS:
            self.tabs.open("https://a.b/", new=True)
        self.tabs.sync()
        self.assertIn('"full": true', self.rendered()[-1])

    def test_no_app_web_means_no_eval(self):
        self.tabs.ensure()
        self.host.app_web = None
        self.tabs.sync()
        self.tabs.open("https://a.b/", new=True)
        self.tabs.sync()
        self.assertEqual(self.made[0].urls, [START])


class TestInternalPageReuse(unittest.TestCase):
    """同源内部页（收藏夹 / 预览）已经开着就切过去：点两次不该叠两个标签。

    外站链接**不**复用——「再开一个」是浏览器的正常动作，点同一链接两次突然
    变成「跳回去」比多一个标签更让人糊涂。
    """

    def setUp(self):
        self.tabs, self.host, self.made = make_tabs()
        self.tabs.ensure()

    def test_same_internal_page_reuses_the_tab(self):
        page = "http://127.0.0.1:8/bookmarks.html"
        self.tabs.open(page, new=True)
        self.tabs.open(page, new=True)
        run_nav(self.host.root)
        self.assertEqual(len(self.tabs.tabs), 2, "第二次只切换，不再建一块")
        self.assertEqual(self.made[-1].urls, [page])
        self.assertEqual(self.tabs.active, self.tabs.tabs[-1].id)

    def test_other_internal_page_still_gets_its_own_tab(self):
        base = "http://127.0.0.1:8/"
        self.tabs.open(base + "bookmarks.html", new=True)
        self.tabs.open(base + "preview?p=x", new=True)
        self.assertEqual(len(self.tabs.tabs), 3)

    def test_external_link_is_never_reused(self):
        self.tabs.open("https://example.com/", new=True)
        self.tabs.open("https://example.com/", new=True)
        self.assertEqual(len(self.tabs.tabs), 3)
        run_nav(self.host.root)                        # 新块的首帧导航晚一拍才发
        navigated = [url for web in self.made for url in web.urls]
        self.assertEqual(navigated.count("https://example.com/"), 2, "两次都真的加载了")

    def test_address_bar_navigation_is_never_reused(self):
        self.tabs.open("http://127.0.0.1:8/bookmarks.html", new=True)
        self.tabs.open("http://127.0.0.1:8/bookmarks.html")
        self.assertEqual(len(self.tabs.tabs), 2, "地址栏回车永远就地导航")


class TestNewTabLoading(unittest.TestCase):
    """新标签加载期间：网页层照常铺好并立刻掀上来（压在应用页下面会被 Chromium 节流）。"""

    def setUp(self):
        self.tabs, self.host, self.made = make_tabs()
        self.start_tab = self.tabs.ensure()      # 预热那块：停在起始页
        self.host.tab = "browser"

    def new_tab(self):
        self.tabs.open("https://a.b/", new=True)
        return self.tabs.current()

    def test_loading_tab_is_placed_and_lifted(self):
        new = self.new_tab()
        self.assertEqual(self.tabs.loading.ids, {new.id})
        self.tabs.place()
        self.assertIsNotNone(new.holder.placed)     # 铺成真实几何，网页照常加载
        self.assertEqual(new.holder.lifted, 1)      # 加载期就掀着，不做不可见层
        self.assertEqual(new.holder.lowered, 0)

    def test_ready_lifts_the_tab_and_clears_loading(self):
        new = self.new_tab()
        self.tabs.loaded((new.id, "https://a.b/"))
        self.assertEqual(self.tabs.loading.ids, set())
        self.assertEqual(new.holder.lifted, 1)
        self.assertIsNone(self.start_tab.holder.placed)

    def test_ready_while_away_never_covers_the_app(self):
        new = self.new_tab()
        self.host.tab = "edit"                  # 用户已经切回笔记
        self.tabs.hide()
        self.tabs.loaded((new.id, "https://a.b/"))
        self.assertIsNone(new.holder.placed)    # 加载完也不许自己盖上来

    def test_loading_page_is_announced_before_the_tab_exists(self):
        before = len(self.host.app_web.calls)
        self.new_tab()
        call = self.host.app_web.calls[before]
        self.assertIn("browserloading.set(true", call)
        self.assertIn("https://a.b/", call)

    def test_sync_pushes_the_loading_ids(self):
        new = self.new_tab()
        self.tabs.sync()
        self.assertIn(f'"loading": [{new.id}]', self.host.app_web.calls[-1])
        self.tabs.loaded((new.id, "https://a.b/"))
        self.tabs.sync()
        self.assertIn('"loading": []', self.host.app_web.calls[-1])


# 注入脚本 / 标签条落地元素的结构断言在 test_browser_tabs_ui.py（同为浏览器标签线，
# 纯源码字符串断言、不依赖这里的 Fake，单独成文件让本文件退回 600 行红线内）。

if __name__ == "__main__":
    unittest.main()
