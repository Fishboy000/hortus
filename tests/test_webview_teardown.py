"""拆 WebView2 的护栏（2026-11-14「网页打不开直接把软件卡死」）。

现场：18:13:57 点链接开了第二个标签，18:15:04 关窗时

    销毁 WebView2 失败：[WinError -1073741795] Windows Error 0xc000001d

之后日志一行都没有，进程还在窗口没了。同一个错误码在 13:13 与 18:30 也出现过，
那两次都正常退出——差别不在错误本身，在**它之后又发生了一次什么**。

tkwebview 的 destroy 是：

    if self.pwebview:
        _ = webview_destroy(self.pwebview)   # 这里抛，下面就跳过了
        self.pwebview = None

而 `TkWebview.__del__` 又调 `self.destroy()`。所以抛错之后同一个失效指针会被
再拆一次、再拆一次，时机落在 Python GC 上。收摊途中撞上一次就再也回不来。

修法不是改 `destroy_web`——**那个函数体碰不得**：这份 webview.dll 的
`webview_destroy` 在 WebView2 状态不干净时有未定义行为，实测只要让 Python 栈帧
布局变一点（同一逻辑只把局部变量名从 `view` 改成 `holder_view`，或多一个 `finally`
块），结果就从「返回 0xc000001d」翻成「当场 SIGSEGV」，3/3 对 3/3 翻转得很干净。
所以：`destroy_web` 保持历史写法，置空单独交给 `forget_web`，由调用点在销毁之后调。

2026-11-15 补第二形状：用户「点 X 完全没反应、窗口还在」。关闭请求走
`TkWindow.destroy()` → `post("win", "close")` → 排进 `self.pending`，等主线程
`pump()` 来读。主线程卡在同步 COM 调用里时队列没人读，`close()` 连入口都到不了，
而保险原先只在 `close()` 里武装——于是永远不武装。所以武装点提前到请求入队那一刻。
"""

from __future__ import annotations

import ast
import ctypes
import inspect
import queue
import textwrap
import time
import unittest
from unittest import mock

from app.platform import native_host, webview_surface
from app.platform.browser_tabs import destroy_web, forget_web
from app.platform.webview_events import install as install_events

DEAD_CODE = -1073741795          # 0xc000001d，按有符号 32 位读出来就是这个


class FakeView:
    """Webview 的替身：pwebview 非空、destroy 可以按需抛错。"""

    def __init__(self, raise_exc=None, null_ptr=False):
        self.pwebview = ctypes.c_void_p(None) if null_ptr else 1
        self.calls = 0
        self._exc = raise_exc

    def destroy(self):
        if self.pwebview is None:
            return                  # tkwebview 里 pwebview 空了就直接返回
        self.calls += 1
        if self._exc:
            raise self._exc         # 抛错时**不清** pwebview，复刻真库的行为
        self.pwebview = None


class FakeWeb:
    def __init__(self, view=None):
        if view is not None:
            self.webview = view


class TestDestroyWebStaysMinimal(unittest.TestCase):
    """`destroy_web` 的函数体是「雷区」，别在里面动结构。"""

    def test_no_finally_block(self):
        # 有 finally 时崩溃栈就落在 webview_destroy 里（实测 3/3 SIGSEGV）
        tree = ast.parse(textwrap.dedent(inspect.getsource(destroy_web)))
        for node in ast.walk(tree):
            if isinstance(node, ast.Try):
                self.assertEqual(node.finalbody, [], "别给 destroy_web 加 finally")

    def test_calls_view_destroy_directly(self):
        view = FakeView()
        destroy_web(FakeWeb(view))
        self.assertEqual(view.calls, 1)
        self.assertIsNone(view.pwebview, "正常路径由 tkwebview 自己清")

    def test_failure_is_swallowed(self):
        view = FakeView(raise_exc=OSError(DEAD_CODE, "0xc000001d"))
        destroy_web(FakeWeb(view))          # 不抛，收摊阶段不能炸
        self.assertEqual(view.calls, 1)
        self.assertIsNotNone(view.pwebview, "这正是不清句柄的真库行为")

    def test_none_web_is_quiet(self):
        destroy_web(None)


class TestForgetWeb(unittest.TestCase):
    """销毁之后的兜底：把 pwebview 清掉，断掉 __del__ 的第二次调用。"""

    def test_clears_handle_after_failure(self):
        view = FakeView(raise_exc=OSError(DEAD_CODE, "0xc000001d"))
        web = FakeWeb(view)
        destroy_web(web)
        forget_web(web)
        self.assertIsNone(view.pwebview, "失败后必须有人把句柄断掉")

        view.destroy()                      # 等价于 TkWebview.__del__
        self.assertEqual(view.calls, 1, "__del__ 不该再摸一次失效指针")

    def test_idempotent_after_success(self):
        view = FakeView()
        web = FakeWeb(view)
        destroy_web(web)
        forget_web(web)                     # 已经空了，什么都不做
        self.assertIsNone(view.pwebview)

    def test_none_and_bare_are_quiet(self):
        forget_web(None)
        forget_web(FakeWeb())               # 只有 holder、没建 WebView2 的降级态

    def test_view_without_pwebview_attr(self):
        class Bare:
            pass

        forget_web(FakeWeb(Bare()))         # 拿不到属性时不抛回 Tk


class TestIsAlive(unittest.TestCase):
    """重试链每 50ms 摸一次句柄，得先问这句。"""

    def test_live(self):
        self.assertTrue(webview_surface.is_alive(FakeWeb(FakeView())))

    def test_after_destroy(self):
        view = FakeView()
        web = FakeWeb(view)
        destroy_web(web)
        forget_web(web)
        self.assertFalse(webview_surface.is_alive(FakeWeb(view)))

    def test_null_pointer_counts_as_dead(self):
        self.assertFalse(webview_surface.is_alive(FakeWeb(FakeView(null_ptr=True))))

    def test_missing_web_view_is_dead(self):
        self.assertFalse(webview_surface.is_alive(FakeWeb()))
        self.assertFalse(webview_surface.is_alive(None))


class TestRetryChainStops(unittest.TestCase):
    """标签关掉之后，延时链不许再把失效句柄塞进 dll。"""

    class Root:
        def __init__(self):
            self.queued = []

        def after(self, ms, fn):
            self.queued.append(ms)

    def test_install_does_not_reschedule_on_dead_web(self):
        view = FakeView()
        web = FakeWeb(view)
        destroy_web(web)
        forget_web(web)
        root = self.Root()
        self.assertFalse(install_events(root, web, {"popup": lambda uri: None}))
        self.assertEqual(root.queued, [], "已销毁的标签不该再排重试")

    def test_paint_stops_on_dead_web(self):
        view = FakeView()
        web = FakeWeb(view)
        destroy_web(web)
        forget_web(web)
        root = self.Root()
        webview_surface.paint(root, web)
        self.assertEqual(root.queued, [])


class TestCloseGuard(unittest.TestCase):
    """主线程卡住时，`after` 也不会跑——保险必须是独立线程。"""

    def _host(self):
        host = native_host.NativeHost.__new__(native_host.NativeHost)
        host._close_guard = None
        host.pending = queue.Queue()
        host.closing = False
        return host

    def test_guard_fires_even_if_main_thread_never_returns(self):
        host = self._host()
        exited = []
        with mock.patch.object(native_host, "CLOSE_GUARD_MS", 60), \
             mock.patch.object(native_host.os, "_exit", exited.append), \
             mock.patch.object(native_host.logging, "shutdown"):
            host._arm_close_guard()
            self.assertIsNotNone(host._close_guard)
            self.assertTrue(host._close_guard.daemon, "必须脱离主线程")
            time.sleep(0.3)                 # 主线程（这里就是测试线程）什么都不做
        self.assertEqual(exited, [0], "到点就该自己走")

    def test_guard_arms_once(self):
        host = self._host()
        with mock.patch.object(native_host, "CLOSE_GUARD_MS", 5000):
            host._arm_close_guard()
            first = host._close_guard
            host._arm_close_guard()
            self.assertIs(host._close_guard, first)
        host._close_guard.cancel()

    def test_close_request_arms_before_main_thread(self):
        """关闭请求只是排进队列：主线程不读它（卡在 COM 里）时，保险也得已经武装并开火。

        这一条就是 2026-11-15「点 X 完全没反应、窗口还在」的形状——原先武装点在
        close() 里面，而 close() 恰恰要靠主线程消化队列才会被调到。
        """
        host = self._host()
        exited = []
        with mock.patch.object(native_host, "CLOSE_GUARD_MS", 60), \
             mock.patch.object(native_host.os, "_exit", exited.append), \
             mock.patch.object(native_host.logging, "shutdown"), \
             mock.patch.object(native_host.logger, "warning"):
            host.post("win", "close")                   # 只入队，pump() 一次都不跑
            self.assertIsNotNone(host._close_guard, "请求入队就该武装，不等主线程")
            self.assertEqual(host.pending.qsize(), 1, "请求仍该留在队列里给主线程")
            time.sleep(0.3)
        self.assertEqual(exited, [0], "主线程没反应也得自己走")

    def test_other_requests_do_not_arm(self):
        host = self._host()
        with mock.patch.object(native_host, "CLOSE_GUARD_MS", 5000):
            host.post("win", "minimize")
            host.post("nav", "back")
            host.post("go", "https://example.com/")
        self.assertIsNone(host._close_guard, "只有 close 该武装保险")

    def test_force_quit_names_which_stage_stuck(self):
        """日志要分得开「主线程没消化请求」和「收摊卡在中间」，否则下次还是猜。"""
        host = self._host()
        with mock.patch.object(native_host.logger, "warning") as warn, \
             mock.patch.object(native_host.os, "_exit"), \
             mock.patch.object(native_host.logging, "shutdown"):
            host.closing = False
            host._force_quit()
            first = warn.call_args[0][0] % tuple(warn.call_args[0][1:])
            host.closing = True
            host._force_quit()
            second = warn.call_args[0][0] % tuple(warn.call_args[0][1:])
        self.assertIn("队列", first)
        self.assertIn("WebView2", second)


if __name__ == "__main__":
    unittest.main()
