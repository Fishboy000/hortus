"""原生宿主纯逻辑单测：地址归一、覆盖层几何、Tk 窗口适配、WebView2 事件的边界。

不起 GUI：只钉住 normalize_url / overlay_rect / popup_url 的分支、TkWindow 交给
WinControl 的那层形状（句柄、几何兜底、动作只入队不执行），以及 webview_events
在「拿不到 COM」时的退让。真拦不拦得住 _blank 由隔离实例探针说话
（tools/_tabs_probe.py，见 docs/05-施工日志/2026-11-10-内置浏览器新窗口拦截.md）。
标签集合本身的规矩在 tests/test_browser_tabs.py。
"""

import ctypes
import json
import os
import sys
import tempfile
import tkinter as tk
import unittest
import uuid
from pathlib import Path
from unittest import mock

from app.platform.browser_url import (display_url, normalize_url, overlay_rect,
                                      popup_url, start_url)
from app.platform.instance import wake_window
from app.platform.tk_window import TkWindow
from app.platform.window import minimize_window

CFG = {"home_url": "about:blank", "search_url": "https://s.example/?q="}


class TestNormalizeUrl(unittest.TestCase):
    def test_empty_goes_home(self):
        self.assertEqual(normalize_url("", CFG), "about:blank")
        self.assertEqual(normalize_url("   ", CFG), "about:blank")
        self.assertEqual(normalize_url(None, CFG), "about:blank")

    def test_scheme_kept(self):
        for url in ("https://a.b/c?d=1", "http://localhost:8080",
                    "file:///C:/tmp/x.html", "about:blank", "ABOUT:blank"):
            self.assertEqual(normalize_url(url, CFG), url)

    def test_domain_gets_https(self):
        self.assertEqual(normalize_url("example.com", CFG), "https://example.com")
        self.assertEqual(normalize_url(" sub.example.com/a ", CFG),
                         "https://sub.example.com/a")

    def test_local_host_and_ip_get_http(self):
        """本机名 / IP 字面量补 http：证书签不了 IP，本地服务与路由器只开 http。

        localhost:8080 一个点都没有，旧实现会掉进搜索词分支——输入本地服务却跳去
        搜索引擎，这是回归重点。
        """
        for raw, want in (
            ("localhost", "http://localhost"),
            ("localhost:8080", "http://localhost:8080"),
            ("localhost:3000/a?b=1", "http://localhost:3000/a?b=1"),
            ("127.0.0.1", "http://127.0.0.1"),
            ("127.0.0.1:8765", "http://127.0.0.1:8765"),
            ("192.168.1.1", "http://192.168.1.1"),
            ("10.0.0.5:8443", "http://10.0.0.5:8443"),
            ("[::1]:9000", "http://[::1]:9000"),
        ):
            self.assertEqual(normalize_url(raw, CFG), want, raw)

    def test_localhost_is_not_a_search_keyword(self):
        """localhost 必须当主机，不能落到搜索分支。"""
        got = normalize_url("localhost:8080", CFG)
        self.assertNotIn("?q=", got)
        self.assertNotIn("s.example", got)

    def test_keyword_goes_search(self):
        got = normalize_url("数字花园 用法", CFG)
        self.assertTrue(got.startswith("https://s.example/?q="))
        self.assertNotIn(" ", got)

    def test_existing_path_becomes_file_uri(self):
        handle, path = tempfile.mkstemp(suffix=".html")
        os.close(handle)
        try:
            self.assertTrue(normalize_url(path, CFG).startswith("file:///"))
        finally:
            os.unlink(path)

    def test_missing_path_is_not_file_uri(self):
        got = normalize_url("./__no_such_file__.html", CFG)
        self.assertFalse(got.startswith("file:///"))


class TestOverlayRect(unittest.TestCase):
    def test_scales_top_by_dpi(self):
        self.assertEqual(overlay_rect(124, 1.5, 1000, 800), (0, 186, 1000, 614))

    def test_no_scale(self):
        self.assertEqual(overlay_rect(100, 1.0, 800, 600), (0, 100, 800, 500))

    def test_negative_top_clamped(self):
        self.assertEqual(overlay_rect(-10, 1.0, 800, 600)[1], 0)

    def test_degenerate_size_stays_positive(self):
        x, y, w, h = overlay_rect(500, 1.0, 0, 300)
        self.assertEqual((x, y), (0, 500))
        self.assertGreaterEqual(w, 1)
        self.assertEqual(h, 1)

    def test_bad_input_falls_back_to_zero(self):
        self.assertEqual(overlay_rect("abc", 0, 10, 20), (0, 0, 10, 20))


class TestStartPage(unittest.TestCase):
    def test_start_page_sits_next_to_index(self):
        self.assertEqual(start_url("http://127.0.0.1:3665/index.html"),
                         "http://127.0.0.1:3665/start.html")

    def test_custom_page_name(self):
        self.assertEqual(start_url("http://h/a/index.html", "x.html"),
                         "http://h/a/x.html")

    def test_empty_app_url_falls_back_to_relative(self):
        self.assertEqual(start_url(""), "start.html")

    def test_start_page_shows_empty_in_address_bar(self):
        page = "http://h/start.html"
        self.assertEqual(display_url(page, page), "")
        self.assertEqual(display_url(page + "#top", page), "")

    def test_other_pages_kept(self):
        self.assertEqual(display_url("https://example.com/", "http://h/start.html"),
                         "https://example.com/")
        self.assertEqual(display_url("", "http://h/start.html"), "")


class TestTkWindow(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.geom = {"x": 10, "y": 20, "w": 300, "h": 200}
        self.win = TkWindow(4242, lambda kind, value: self.sent.append((kind, value)),
                            self.geom)

    def test_handle_shape_matches_pywebview(self):
        self.assertEqual(self.win.native.Handle.ToInt64(), 4242)

    def test_geometry_fallback_reads_last_configure(self):
        got = (self.win.x, self.win.y, self.win.width, self.win.height)
        self.assertEqual(got, (10, 20, 300, 200))

    def test_actions_are_queued_not_executed(self):
        self.win.minimize()
        self.win.maximize()
        self.win.restore()
        self.win.destroy()
        self.assertEqual(self.sent, [("win", "minimize"), ("win", "maximize"),
                                     ("win", "restore"), ("win", "close")])

    def test_title_comes_from_config(self):
        self.assertTrue(self.win.title)


class TestNativeHostRouting(unittest.TestCase):
    def test_startup_messages_work_before_download_manager_exists(self):
        from app.platform.native_host import NativeHost

        host = NativeHost(None)
        host.handle("tab", "edit")
        host.handle("layout", 158)
        host.handle("download", ("start", 1, 0, 0))

    def test_download_is_routed_after_manager_exists(self):
        from app.platform.native_host import NativeHost

        calls = []

        class Downloads:
            def handle(self, value):
                calls.append(value)

        host = NativeHost(None)
        host.tabs.downloads = Downloads()
        host.handle("download", ("start", 1, 0, 0))
        self.assertEqual(calls, [("start", 1, 0, 0)])


class TestConfigureLayout(unittest.TestCase):
    """窗口 Configure 的热路径：纯移动不重铺，尺寸变了才更新浏览器层。"""

    def setUp(self):
        from app.platform.native_host import NativeHost

        self.host = NativeHost(None)
        self.host.geom = {"x": 0, "y": 0, "w": 1200, "h": 800}
        self.host.schedule_corner = mock.Mock()
        self.host.drop_corner = mock.Mock()
        self.host.tabs.refresh = mock.Mock()
        self.host.tabs.schedule_refresh = mock.Mock()

    def event(self, **kw):
        values = {"x": 0, "y": 0, "width": 1200, "height": 800}
        values.update(kw)
        return mock.Mock(widget=None, **values)

    def test_pure_move_does_not_relayout_browser(self):
        self.host.on_configure(self.event(x=40, y=30))
        self.host.schedule_corner.assert_not_called()
        self.host.tabs.refresh.assert_not_called()
        self.host.tabs.schedule_refresh.assert_not_called()
        self.assertEqual(self.host.geom, {"x": 40, "y": 30, "w": 1200, "h": 800})

    def test_resize_refreshes_visible_browser_immediately(self):
        self.host.tab = "browser"
        self.host.on_configure(self.event(width=1280, height=900))
        self.host.tabs.refresh.assert_called_once()
        self.host.tabs.schedule_refresh.assert_not_called()

    def test_growing_window_drops_the_smaller_corner_region_first(self):
        self.host.on_configure(self.event(width=1280, height=900))
        self.host.drop_corner.assert_called_once()

    def test_shrinking_window_keeps_the_larger_region_until_settle(self):
        self.host.on_configure(self.event(width=1100, height=700))
        self.host.drop_corner.assert_not_called()
        self.host.schedule_corner.assert_called_once()

    def test_resize_settles_hidden_browser_instead_of_per_frame_place(self):
        self.host.on_configure(self.event(width=1280, height=900))
        self.host.tabs.refresh.assert_not_called()
        self.host.tabs.schedule_refresh.assert_called_once()


class TestDragUnitDeclaration(unittest.TestCase):
    """壳里外部拖放的坐标是物理像素，得靠这份声明告诉页面（见 attachdrop.js::pointOf）。

    真 WebView2 起不来，这里只钉住契约：走 init（每个新文档都执行）、失败不外抛。
    """

    def test_declares_physical_unit_via_init(self):
        from app.platform.webview_surface import declare_drag_unit

        calls = []

        class Web:
            def init(self, js):
                calls.append(js)

        self.assertTrue(declare_drag_unit(Web()))
        self.assertEqual(len(calls), 1)
        self.assertIn("__dgDragUnit", calls[0])
        self.assertIn("physical", calls[0])

    def test_missing_web_is_false(self):
        from app.platform.webview_surface import declare_drag_unit

        self.assertFalse(declare_drag_unit(None))

    def test_init_failure_does_not_raise(self):
        from app.platform.webview_surface import declare_drag_unit

        class Web:
            def init(self, js):
                raise OSError("webview 还没就绪")

        self.assertFalse(declare_drag_unit(Web()))


class TestPopupUrl(unittest.TestCase):
    """_blank / window.open 交回来的地址：只有完整地址值得在当前层导航。"""

    def test_absolute_urls_kept(self):
        for url in ("https://example.com/a?b=1", "http://127.0.0.1:8/x.html",
                    "file:///C:/tmp/x.html"):
            self.assertEqual(popup_url(url), url)

    def test_spaces_stripped(self):
        self.assertEqual(popup_url("  https://a.b/c  "), "https://a.b/c")

    def test_shells_and_blobs_dropped(self):
        # about:blank 是「先开空壳再写文档」，data:/blob: 同理；
        # 放进 normalize_url 会被当搜索词，放进 navigate 会擦掉当前页
        for text in ("", "   ", None, "about:blank", "javascript:void(0)",
                     "data:text/html,<p>hi</p>", "blob:https://a.b/uuid"):
            self.assertEqual(popup_url(text), "")


class TestReportJsPopup(unittest.TestCase):
    """注入脚本上报 window.open 前必须把协议相对地址绝对化。

    2026-11-20 B 站搜索「没反应」：`window.open('//search.bilibili.com/all?…')`
    原样报回宿主，被 popup_url 判空丢弃，日志只剩一行「不是网页」。空参数必须
    退回 rawOpen——new URL(undefined) 会解析成当前域的 /undefined。
    """

    def test_popup_absolutizes_and_keeps_empty_fallback(self):
        from app.platform.browser_report import REPORT_JS
        self.assertIn("new URL(String(url), location.href).href", REPORT_JS)
        self.assertIn("if (!url) return false;", REPORT_JS)
        self.assertIn("return rawOpen.apply(window, arguments)", REPORT_JS)
        self.assertIn("call('reportPopup', abs)", REPORT_JS)



class TestEventsGuid(unittest.TestCase):
    """GUID 的字节序：字段按小端铺，尾部 8 字节原序——抄错就是 E_NOINTERFACE。"""

    def test_matches_uuid_bytes_le(self):
        from app.platform import webview_events as we

        for text in (we.IID_CORE, "4d00c0d1-9434-4eb6-8078-8697a560334f"):
            built = ctypes.string_at(ctypes.byref(we._guid(text)), 16)
            self.assertEqual(built, uuid.UUID(text).bytes_le)


class TestEventsComAccess(unittest.TestCase):
    """摸 COM 的那几层：越界、类型不符一律当失败，绝不把异常抛回 Tk。"""

    def setUp(self):
        from app.platform import webview_events as we

        self.we = we
        self.hooks = {"popup": lambda uri: None, "title": lambda text: None}

    def test_call_on_null_object_returns_none(self):
        self.assertIsNone(self.we._call(self.we._QI, 0, 0))

    def test_query_null_object_is_zero(self):
        self.assertEqual(self.we._query(0, self.we.IID_CORE), 0)

    def test_missing_user_flag_counts_as_user_click(self):
        # 读不到 IsUserInitiated 时按「用户点的」处理：宁可多开标签，不能点了没反应
        self.assertTrue(self.we._user_initiated(0))

    def test_popup_without_args_is_quiet(self):
        sent = []
        addr = self.we._sink(self.we._h_popup, sent.append)
        self.assertEqual(self.we._h_popup(addr, 0, 0), 0)
        self.assertEqual(sent, [])

    def test_title_without_sender_is_quiet(self):
        sent = []
        addr = self.we._sink(self.we._h_title, sent.append)
        self.assertEqual(self.we._h_title(addr, 0, 0), 0)
        self.assertEqual(sent, [])

    def test_read_text_on_null_object_is_empty(self):
        self.assertEqual(self.we._read_text(0, self.we.CORE_GET_TITLE), "")

    def test_core_handle_survives_missing_handle(self):
        # 替身要带上 pwebview：真实 TkWebview 一定有它，is_alive 靠它判「这块还在」
        class Inner:
            pwebview = 1

            def get_native_handle(self, kind):
                return 0

        class Web:
            webview = Inner()

        self.assertEqual(self.we._core_handle(Web()), 0)
        self.assertFalse(self.we.available(Web()))

    def test_core_handle_swallows_backend_error(self):
        # 替身要带上 pwebview：真实 TkWebview 一定有它，is_alive 靠它判「这块还在」
        class Inner:
            pwebview = 1

            def get_native_handle(self, kind):
                raise RuntimeError("webview 已销毁")

        class Web:
            webview = Inner()

        self.assertEqual(self.we._core_handle(Web()), 0)

    def test_install_retries_then_gives_up(self):
        # 替身要带上 pwebview：真实 TkWebview 一定有它，is_alive 靠它判「这块还在」
        class Inner:
            pwebview = 1

            def get_native_handle(self, kind):
                return 0

        class Web:
            webview = Inner()

        class Root:
            def __init__(self):
                self.queued = []

            def after(self, ms, fn):
                self.queued.append(ms)

        root = Root()
        self.assertFalse(self.we.install(root, Web(), self.hooks))
        self.assertEqual(root.queued, [self.we.RETRY_MS])
        # 轮询次数用完就不再排下一次，只返回 False（应用照常跑，只是功能降级）
        self.assertFalse(self.we.install(root, Web(), self.hooks,
                                         tries=self.we.RETRY_TRIES))
        self.assertEqual(len(root.queued), 1)

    def test_dead_tk_root_does_not_raise(self):
        # 替身要带上 pwebview：真实 TkWebview 一定有它，is_alive 靠它判「这块还在」
        class Inner:
            pwebview = 1

            def get_native_handle(self, kind):
                return 0

        class Web:
            webview = Inner()

        class Root:
            def after(self, ms, fn):
                raise tk.TclError("main window is gone")

        self.assertFalse(self.we.install(Root(), Web(), self.hooks))


class TestWakeWindow(unittest.TestCase):
    """二次启动唤窗：按 PID 圈定自己的窗口，最小化走异步还原再置前。

    2026-12-23 回归：Win11 的 shell 会给任务栏窗口建一个同名的 TabProxyWindow
    （属于 explorer.exe），旧实现 FindWindowW(None, 标题) 先撞上它、PID 校验不过
    就静默失效。所以这里钉死「只认自己 PID 枚举出来的窗口」，不再按标题全局找。
    """

    def fake_user32(self, iconic: bool):
        user32 = mock.Mock()
        user32.GetForegroundWindow.side_effect = [999, 101]   # 设一次就回到前台
        user32.IsIconic.side_effect = [iconic, False] if iconic else [False]
        return user32

    def test_missing_pid_or_title_is_false(self):
        self.assertFalse(wake_window(0, "Hortus"))
        self.assertFalse(wake_window(1234, ""))

    def test_own_windows_prefers_exact_title(self):
        from app.platform import instance_wake
        with mock.patch.object(instance_wake, "_own_windows",
                               return_value=[(7, "别的窗口"), (9, "Hortus · 数字花园")]):
            self.assertEqual(instance_wake._pick_window(4242, "Hortus · 数字花园"), 9)

    def test_own_windows_falls_back_to_first_when_title_changed(self):
        from app.platform import instance_wake
        with mock.patch.object(instance_wake, "_own_windows", return_value=[(7, "新标题")]):
            self.assertEqual(instance_wake._pick_window(4242, "Hortus · 数字花园"), 7)

    def test_no_owned_window_is_false(self):
        from app.platform import instance_wake
        with mock.patch.object(instance_wake, "_own_windows", return_value=[]):
            self.assertFalse(wake_window(4242, "Hortus · 数字花园"))

    @unittest.skipUnless(sys.platform == "win32", "Win32 专用")
    def test_unknown_title_is_false(self):
        self.assertFalse(wake_window(os.getpid(), "__no_such_window_title__"))

    @unittest.skipUnless(sys.platform == "win32", "Win32 专用")
    def test_minimized_window_is_restored_and_focused(self):
        from app.platform import instance_wake
        user32 = self.fake_user32(True)
        with mock.patch.object(instance_wake, "_pick_window", return_value=101), \
                mock.patch.object(ctypes.windll, "user32", user32):
            self.assertTrue(wake_window(4242, "Hortus · 数字花园"))
        user32.IsIconic.assert_called_with(101)
        user32.ShowWindowAsync.assert_called_once_with(101, 9)
        user32.ShowWindow.assert_not_called()        # 同步 ShowWindow 会重入 WebView2
        user32.SetForegroundWindow.assert_called_once_with(101)

    @unittest.skipUnless(sys.platform == "win32", "Win32 专用")
    def test_normal_window_is_focused_without_restore(self):
        from app.platform import instance_wake
        user32 = self.fake_user32(False)
        with mock.patch.object(instance_wake, "_pick_window", return_value=101), \
                mock.patch.object(ctypes.windll, "user32", user32):
            self.assertTrue(wake_window(4242, "Hortus · 数字花园"))
        user32.ShowWindowAsync.assert_not_called()
        user32.ShowWindow.assert_not_called()
        user32.SetForegroundWindow.assert_called_once_with(101)

    @unittest.skipUnless(sys.platform == "win32", "Win32 专用")
    def test_foreground_lock_fallback_attaches_input(self):
        """直接 SetForegroundWindow 被前台锁拦住时，借前台线程输入队列再试。"""
        from app.platform import instance_wake
        user32 = mock.Mock()
        user32.IsIconic.return_value = False
        user32.GetForegroundWindow.side_effect = [999, 999, 999, 101]
        user32.GetWindowThreadProcessId.return_value = 42
        with mock.patch.object(instance_wake, "_pick_window", return_value=101), \
                mock.patch.object(ctypes.windll, "user32", user32):
            self.assertTrue(wake_window(4242, "Hortus · 数字花园"))
        user32.AttachThreadInput.assert_any_call(
            ctypes.windll.kernel32.GetCurrentThreadId(), 42, True)
        user32.AttachThreadInput.assert_any_call(
            ctypes.windll.kernel32.GetCurrentThreadId(), 42, False)
        user32.SetWindowPos.assert_not_called()


class TestMinimizeWindow(unittest.TestCase):
    """最小化必须走异步：同步 ShowWindow 会在 ctypes 释放 GIL 时派发窗口消息，
    WebView2 回调再进 Python 会把线程状态打空（2026-12-15 最小化崩溃）。"""

    def test_uses_show_window_async(self):
        user32 = mock.Mock()
        user32.GetAncestor.return_value = 101
        with mock.patch("app.platform.window._win32", return_value=(user32, None)):
            self.assertTrue(minimize_window(4242))
        user32.GetAncestor.assert_called_once_with(4242, 2)
        user32.ShowWindowAsync.assert_called_once_with(101, 6)
        user32.ShowWindow.assert_not_called()

    def test_falls_back_when_async_missing(self):
        user32 = mock.Mock(spec=["GetAncestor", "ShowWindow"])
        user32.GetAncestor.return_value = 101
        with mock.patch("app.platform.window._win32", return_value=(user32, None)):
            self.assertTrue(minimize_window(4242))
        user32.ShowWindow.assert_called_once_with(101, 6)


if __name__ == "__main__":
    unittest.main()
