"""壁纸视频的可见性通知：谁在放、谁该停。不起真 WebView，只看 eval 了什么。"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from app.platform.browser_tabs import BrowserTabs


class FakeHolder:
    def __init__(self):
        self.placed = []

    def place(self, **kwargs):
        self.placed.append(kwargs)

    def place_forget(self):
        self.placed.append("forget")

    def lower(self):
        pass

    def lift(self):
        pass

    def destroy(self):
        pass


class FakeWeb:
    def __init__(self, fail: bool = False):
        self.evals = []
        self.fail = fail

    def eval(self, js):
        if self.fail:
            raise OSError("句柄没了")
        self.evals.append(js)


class FakeRoot:
    def __init__(self):
        self.bindings = []

    def bind(self, sequence, fn, add=None):
        self.bindings.append((sequence, fn))

    def after(self, delay, fn):
        return 1

    def after_cancel(self, job):
        pass

    def winfo_width(self):
        return 1200

    def winfo_height(self):
        return 800


class FakeHost:
    def __init__(self):
        self.root = FakeRoot()
        self.scale = 1.0
        self.top_css = 100.0
        self.tab = "browser"
        self.closing = False
        self.hwnd = 0
        self.start = "http://127.0.0.1:8/start.html"
        self.app_web = None


def make_tabs(count: int = 2):
    host = FakeHost()
    tabs = BrowserTabs(host, factory=lambda: None)
    tabs.tabs = [SimpleNamespace(id=i + 1, holder=FakeHolder(), web=FakeWeb())
                 for i in range(count)]
    tabs.active = 1
    return tabs, host


def awake_calls(tab):
    return [js for js in tab.web.evals if "setAwake" in js]


class TestMediaFollow(unittest.TestCase):
    def setUp(self) -> None:
        self.tabs, self.host = make_tabs()
        self.patch = mock.patch("app.platform.browser_layout.is_minimized",
                                return_value=False)
        self.minimized = self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_可见标签唤醒且不重复通知(self) -> None:
        self.tabs.place()
        self.assertEqual(awake_calls(self.tabs.tabs[0]), [
            "window.DGStart&&DGStart.wallpaperMedia&&DGStart.wallpaperMedia.setAwake(true);"])
        before = list(self.tabs.tabs[0].web.evals)
        self.tabs.place()
        self.assertEqual(self.tabs.tabs[0].web.evals, before)   # 状态没变不 eval

    def test_切回笔记就暂停(self) -> None:
        self.tabs.place()
        self.host.tab = "edit"
        self.tabs.hide()
        self.assertIn("setAwake(false)", awake_calls(self.tabs.tabs[0])[-1])

    def test_应用页浮层压住时暂停_抽屉让位时不暂停(self) -> None:
        self.tabs.place()
        self.host.tab = "browser"
        self.tabs.overlay = True
        self.tabs.place()
        self.assertIn("setAwake(false)", awake_calls(self.tabs.tabs[0])[-1])
        self.tabs.dock = 120.0        # 助手抽屉：网页缩到左侧，仍然看得见
        self.tabs.place()
        self.assertIn("setAwake(true)", awake_calls(self.tabs.tabs[0])[-1])

    def test_窗口最小化暂停_还原恢复(self) -> None:
        self.tabs.place()
        self.minimized.return_value = True
        self.tabs.media_follow()
        self.assertIn("setAwake(false)", awake_calls(self.tabs.tabs[0])[-1])
        self.minimized.return_value = False
        self.tabs.media_follow()
        self.assertIn("setAwake(true)", awake_calls(self.tabs.tabs[0])[-1])

    def test_加载中的标签掀着也放壁纸(self) -> None:
        self.tabs.loading.ids.add(1)
        self.tabs.place()
        self.assertIn("setAwake(true)", awake_calls(self.tabs.tabs[0])[-1])
        self.tabs.loading.ids.discard(1)

    def test_换标签时旧的停新的放(self) -> None:
        self.tabs.place()
        self.tabs.active = 2
        self.tabs.place()
        self.assertIn("setAwake(false)", awake_calls(self.tabs.tabs[0])[-1])
        self.assertIn("setAwake(true)", awake_calls(self.tabs.tabs[1])[-1])

    def test_页面换文档后重发一次(self) -> None:
        self.tabs.place()
        before = len(awake_calls(self.tabs.tabs[0]))
        self.tabs.media_reset()
        self.assertEqual(len(awake_calls(self.tabs.tabs[0])), before + 1)

    def test_通知失败不影响铺放(self) -> None:
        self.tabs.tabs[0].web.fail = True
        self.tabs.place()                 # 不抛就是过
        self.assertEqual(self.tabs._awake, 1)

    def test_关掉正在放的那块后状态清空(self) -> None:
        self.tabs.place()
        self.assertEqual(self.tabs._awake, 1)
        self.tabs.close(1)
        self.assertNotEqual(self.tabs._awake, 1)

    def test_巡检只在浏览器标签亮着时续期(self) -> None:
        self.tabs.place()
        self.assertIsNotNone(self.tabs._media_job)      # 亮着 → 开了低频巡检
        self.host.tab = "edit"
        self.tabs._media_tick()                          # 切回笔记 → 不再续期
        self.assertIsNone(self.tabs._media_job)


if __name__ == "__main__":
    unittest.main()