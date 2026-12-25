"""外链进内置浏览器：宿主侧的路由与地址取舍。

不起 GUI：`NativeHost.__new__` 造一个只有 `tabs` / `app_web` 的壳，把 `openurl` /
`popup` 两条入口走一遍——它们该不该开标签、该不该把顶栏切到浏览器、认不出来的
地址是不是真的被丢掉。前端那半段（点哪个链接算外链）在 tools/_tabs_ui.js。
"""

import types
import unittest

from app.platform.native_host import NativeHost

START = "http://127.0.0.1:8765/start.html"


class FakeTabs:
    """只记 open / popup；其余入口按原样摆着——handle() 建路由表时会摸它们。"""

    def __init__(self):
        self.calls = []

    def open(self, text, new=False):
        self.calls.append(("open", text, new))

    def popup(self, uri):
        self.calls.append(("popup", uri))

    def nav(self, _cmd):
        pass

    def retry(self, _value):
        pass

    def page(self, _value):
        pass

    def set_title(self, _value):
        pass

    def loaded(self, _value):
        pass

    def command(self, _value):
        pass

    def set_overlay(self, on):
        self.calls.append(("overlay", on))

    def set_dock(self, value):
        self.calls.append(("dock", value))

    # 收藏夹浮层 / 星标卡片画在网页里，宿主路由表会摸这两个入口；这里只占位
    def bm_panel(self, _value):
        pass

    def fav_panel(self, _value):
        pass

    def history_panel(self, _value):
        pass

    # handle() 建路由表时会摸 translator.route；这里只要它在，不验翻译行为
    translator = types.SimpleNamespace(route=lambda value: None,
                                       bind_app=lambda app: None)


class FakeAppWeb:
    def __init__(self):
        self.evals = []

    def eval(self, js):
        self.evals.append(js)

    def switched(self):
        return any("switchTab('browser')" in js for js in self.evals)


def make_host(app_web=True):
    """只装两条入口要摸的东西：标签集合与前端页。"""
    host = NativeHost.__new__(NativeHost)
    host.tabs = FakeTabs()
    host.app_web = FakeAppWeb() if app_web else None
    return host


class TestOpenExternal(unittest.TestCase):
    """笔记 / 聊天里点外链：切到浏览器 tab 并另开一个标签。"""

    def test_http_opens_a_new_tab_and_switches(self):
        host = make_host()
        host.handle("openurl", "https://www.myfreemp3.com.cn/")
        self.assertEqual(host.tabs.calls, [("open", "https://www.myfreemp3.com.cn/", True)])
        self.assertTrue(host.app_web.switched())

    def test_http_scheme_is_case_insensitive(self):
        host = make_host()
        host.handle("openurl", "HTTP://example.com/a")
        self.assertEqual(host.tabs.calls[0][1], "HTTP://example.com/a")

    def test_hash_and_empty_are_dropped(self):
        host = make_host()
        for bad in ("", "   ", None, "#anchor", "docs/a.md", "//example.com/x"):
            host.open_external(bad)
        self.assertEqual(host.tabs.calls, [])
        self.assertEqual(host.app_web.evals, [])

    def test_non_http_schemes_are_dropped(self):
        host = make_host()
        for bad in ("file:///C:/tmp/a.html", "mailto:a@b.c", "javascript:alert(1)",
                    "about:blank", "data:text/html,x"):
            host.open_external(bad)
        self.assertEqual(host.tabs.calls, [])
        self.assertFalse(host.app_web.switched())

    def test_reaching_the_cap_still_switches(self):
        """标签满了只由 BrowserTabs 提示；顶栏照样该切过去，用户才看得见那句提示。"""
        host = make_host()
        host.tabs.open = lambda text, new=False: host.tabs.calls.append(("refused", text))
        host.open_external("https://a.b/")
        self.assertTrue(host.app_web.switched())


class TestOpenPopup(unittest.TestCase):
    """应用页与浏览器页共用的 `_blank` 兜底。"""

    def test_popup_with_url_switches(self):
        host = make_host()
        host.handle("popup", "https://a.b/x")
        self.assertEqual(host.tabs.calls, [("popup", "https://a.b/x")])
        self.assertTrue(host.app_web.switched())

    def test_blank_shell_does_not_switch(self):
        """`window.open()` 空壳：不导航，也别把用户从笔记里拽走。

        过滤放在 `open_popup` 而不是往下的 `tabs.popup`：那条路只判空串，
        `about:blank` / `data:` 是**真值**，会一路走到 `normalize_url` 被当成搜索词
        拼进查询串——用户点一个 `window.open()` 就多出一个搜索标签。
        （早先这段过滤在 `webview_events` 的 COM 回调里做，所以 `tabs.popup` 拿到的
        一直是筛过的地址；改走注入脚本之后没人筛了，得在这里补上。）
        """
        host = make_host()
        for uri in ("about:blank", "", " ", "data:text/html,x"):
            host.open_popup(uri)
        self.assertEqual(host.tabs.calls, [])          # 一个都不往下传
        self.assertEqual(host.app_web.evals, [])


class TestTranslateRoute(unittest.TestCase):
    """翻译事件统一走宿主的 xlate 队列，宿主只负责转交，状态归 TranslatorHub。"""

    def test_xlate_reaches_translator(self):
        host = make_host()
        seen = []
        host.tabs.translator = types.SimpleNamespace(route=seen.append)
        host.handle("xlate", ("on", "english"))
        self.assertEqual(seen, [("on", "english")])


class TestFocusBrowser(unittest.TestCase):
    def test_without_app_web_is_quiet(self):
        host = make_host(app_web=False)
        host.focus_browser()
        host.open_external("https://a.b/")
        self.assertEqual(host.tabs.calls, [("open", "https://a.b/", True)])

    def test_eval_is_guarded_for_a_half_built_page(self):
        """前端可能还没装配完：表达式必须短路，不能是裸的 switchTab 调用。"""
        host = make_host()
        host.focus_browser()
        js = host.app_web.evals[0]
        self.assertIn("window.Garden &&", js)
        self.assertTrue(js.rstrip().endswith(";"))


class TestOverlayRoute(unittest.TestCase):
    """页面浮层开合要原样送到浏览器层，否则抽屉会被原生窗口一直盖着。"""

    def test_overlay_flag_reaches_the_tabs(self):
        host = make_host()
        host.handle("overlay", True)
        host.handle("overlay", False)
        self.assertEqual(host.tabs.calls, [("overlay", True), ("overlay", False)])

    def test_dock_width_reaches_the_tabs(self):
        """助手抽屉的让位宽度要原样送到浏览器层，关掉时归零。"""
        host = make_host()
        host.handle("dock", (True, 404.0))
        host.handle("dock", (False, 0.0))
        self.assertEqual(host.tabs.calls, [("dock", (True, 404.0)),
                                           ("dock", (False, 0.0))])


if __name__ == "__main__":
    unittest.main()
