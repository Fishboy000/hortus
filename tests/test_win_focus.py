"""win_focus 的控制流：只测不碰 Win32 的那部分（真窗口不参与单测）。

真正的「窗口在前台 + 焦点落在 Chromium 窗口」需要 GUI 会话，由探针与实机确认；
这里锁两件事：重试闸门（窗口已关立刻停、控件没就绪排下一轮、轮次用完放弃），
以及「硬抢前台只发生在头一秒」——否则用户刚启动就切走时窗口会被一直拽回来。
"""

import sys
import unittest

from app.platform import win_focus


class _Root:
    """Tk root 的最小替身：只记 after 被排了几次。"""

    def __init__(self):
        self.calls = []

    def after(self, ms, fn):
        self.calls.append(ms)


@unittest.skipUnless(sys.platform == "win32", "Win32 焦点逻辑只在 Windows 上有意义")
class TestGrab(unittest.TestCase):
    def test_closed_window_stops_immediately(self):
        root = _Root()
        win_focus.grab(root, 0, lambda: True)
        self.assertEqual(root.calls, [], "窗口已经关了就不该再排重试")

    def test_retries_while_control_not_ready(self):
        root = _Root()
        win_focus.grab(root, 0, lambda: False)
        self.assertEqual(root.calls, [win_focus.RETRY_MS],
                         "WebView2 控件还没建好 → 排下一轮")

    def test_gives_up_after_retries(self):
        root = _Root()
        win_focus.grab(root, 0, lambda: False, tries=win_focus.RETRIES)
        self.assertEqual(root.calls, [], "轮次用完就放弃，不无限重试")


@unittest.skipUnless(sys.platform == "win32", "Win32 焦点逻辑只在 Windows 上有意义")
class TestForceWindow(unittest.TestCase):
    """把 focus_webview 换成假实现，只观察 grab 传给它的 force 值。"""

    def setUp(self):
        self.orig = win_focus.focus_webview
        self.seen = []

    def tearDown(self):
        win_focus.focus_webview = self.orig

    def _stub(self, results):
        def fake(hwnd, force=True):
            self.seen.append(force)
            return results.pop(0) if results else False

        win_focus.focus_webview = fake

    def test_stops_once_focus_lands(self):
        self._stub([True])
        root = _Root()
        win_focus.grab(root, 123, lambda: False)
        self.assertEqual(root.calls, [], "成功一次就该收摊，不再排重试")
        self.assertEqual(self.seen, [True])

    def test_force_only_during_warmup(self):
        self._stub([False] * win_focus.FORCE_TRIES + [True])
        root = _Root()
        for i in range(win_focus.FORCE_TRIES + 1):
            win_focus.grab(root, 123, lambda: False, tries=i)
        self.assertEqual(self.seen[:win_focus.FORCE_TRIES],
                         [True] * win_focus.FORCE_TRIES, "头一秒允许硬抢前台")
        self.assertFalse(self.seen[-1], "过了热身轮就只校验，不把切走的窗口拽回来")


@unittest.skipUnless(sys.platform == "win32", "Win32 焦点逻辑只在 Windows 上有意义")
class TestInputRank(unittest.TestCase):
    """这条容易被「看起来更对」的直觉改回去，用实测结论钉住。"""

    def test_controller_beats_render_widget(self):
        self.assertLess(
            win_focus._INPUT_RANK["Chrome_WidgetWin_1"],
            win_focus._INPUT_RANK["Chrome_RenderWidgetHostHWND"],
            "控制器必须优先：给渲染窗时 Win32 焦点看着对，但 document.hasFocus() 仍是 false，"
            "页面一个 keydown 都收不到（win_focus.py 末尾有实测表）",
        )

    def test_both_classes_are_recognised(self):
        self.assertEqual(len(win_focus._INPUT_RANK), 2, "两个类名都要认，漏一个会让判据永远失败")


if __name__ == "__main__":
    unittest.main()
