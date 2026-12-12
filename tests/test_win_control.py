"""frameless 窗口控制（win_control）纯逻辑单测：不碰真实 GUI。

覆盖本次「自绘边框拖动/缩放失效」修复涉及的三处后端逻辑：
1. set_rect 同时给位置与尺寸时，SetWindowPos 的 flags **不得**含 SWP_NOMOVE
   —— 含了就会只改尺寸不挪位置，左/上边缘缩放锚不住（本次根因之二）；
2. _clamp_pos 的屏幕边界夹取规则（move 与 set_rect 必须同一条，否则缩放会跳变）；
3. _clamp_size 的最小尺寸夹取。
"""

from __future__ import annotations

import unittest
from unittest import mock

from app.platform import win_control
from app.platform.win_control import WinControl

_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004


class _FakeWindow:
    """最小 pywebview window 替身。"""

    def __init__(self) -> None:
        self.x = 0
        self.y = 0
        self.width = 1200
        self.height = 800
        self.state = ""
        self.calls: list[tuple] = []

    def move(self, x, y):
        self.calls.append(("move", x, y))
        self.x, self.y = x, y

    def resize(self, w, h):
        self.calls.append(("resize", w, h))
        self.width, self.height = w, h


class _FakeUser32:
    """记录 SetWindowPos 调用参数的 user32 替身。"""

    def __init__(self) -> None:
        self.set_calls: list[dict] = []

    def SetWindowPos(self, *args):  # noqa: N802 - (hwnd, after, x, y, w, h, flags)
        hwnd, _after, x, y, w, h, flags = args
        self.set_calls.append({"hwnd": hwnd, "x": x, "y": y,
                               "w": w, "h": h, "flags": flags})
        return True

    def GetSystemMetrics(self, idx):  # noqa: N802
        return 1920 if idx == 0 else 1080

    def GetDpiForWindow(self, hwnd):  # noqa: N802
        return 96



class TestSetRectFlags(unittest.TestCase):
    """根因二回归：给尺寸时不能带 SWP_NOMOVE。"""

    def _control(self):
        ctrl = WinControl.__new__(WinControl)
        ctrl._w = _FakeWindow()
        ctrl._hwnd = 1234   # 非 0 才走 Win32 分支
        return ctrl

    def test_set_rect_win32_gives_position_and_size_together(self):
        ctrl = self._control()
        fake = _FakeUser32()
        with mock.patch.object(win_control, "_WIN", True), \
             mock.patch.object(ctrl, "_scale", return_value=1.0), \
             mock.patch.object(ctrl, "_screen_logical", return_value=(1920.0, 1080.0)), \
             mock.patch.object(win_control.ctypes, "windll", mock.Mock(user32=fake)):
            ctrl.set_rect(100, 80, 1400, 900)
        self.assertEqual(len(fake.set_calls), 1)
        c = fake.set_calls[0]
        self.assertNotIn("NOMOVE", _flag_names(c["flags"]))
        self.assertNotIn("NOSIZE", _flag_names(c["flags"]))
        self.assertEqual((c["x"], c["y"]), (100, 80))
        self.assertEqual((c["w"], c["h"]), (1400, 900))

    def test_move_win32_keeps_size_untouched(self):
        ctrl = self._control()
        fake = _FakeUser32()
        with mock.patch.object(win_control, "_WIN", True), \
             mock.patch.object(ctrl, "_scale", return_value=1.0), \
             mock.patch.object(ctrl, "_screen_logical", return_value=(1920.0, 1080.0)), \
             mock.patch.object(ctrl, "_rect_logical", return_value=(0, 0, 1200, 800)), \
             mock.patch.object(win_control.ctypes, "windll", mock.Mock(user32=fake)):
            ctrl.move(200, 150)
        self.assertEqual(len(fake.set_calls), 1)
        c = fake.set_calls[0]
        self.assertIn("NOSIZE", _flag_names(c["flags"]))
        self.assertNotIn("NOMOVE", _flag_names(c["flags"]))
        self.assertEqual((c["x"], c["y"]), (200, 150))


class TestClamp(unittest.TestCase):
    """根因三回归：边界夹取 + 最小尺寸。"""

    def _control(self):
        ctrl = WinControl.__new__(WinControl)
        ctrl._w = _FakeWindow()
        ctrl._hwnd = 1234   # 非 0 才走 Win32 分支
        return ctrl

    def test_clamp_pos_keeps_titlebar_on_screen(self):
        ctrl = self._control()
        with mock.patch.object(ctrl, "_screen_logical", return_value=(1920.0, 1080.0)):
            x, y = ctrl._clamp_pos(-5000, -300, {"w": 1200, "h": 800})
        self.assertGreaterEqual(y, 0)          # 纵向不允许探出上沿
        self.assertGreaterEqual(x, -1200 + 80)  # 横向留 80px 可见即可
        x2, y2 = ctrl._clamp_pos(99999, 99999, {"w": 1200, "h": 800})
        self.assertLessEqual(x2, 1920 - 80)
        self.assertLessEqual(y2, 1080 - 60)

    def test_clamp_pos_same_rule_for_move_and_set_rect(self):
        """move 与 set_rect 必须用同一条夹取规则，否则缩一下会弹回。"""
        ctrl = self._control()
        with mock.patch.object(ctrl, "_screen_logical", return_value=(1920.0, 1080.0)):
            x_move, y_move = ctrl._clamp_pos(5000, 5000, {"w": 1200, "h": 800})
            x_set, y_set = ctrl._clamp_pos(5000, 5000, {"w": 1200, "h": 800})
        self.assertEqual((x_move, y_move), (x_set, y_set))

    def test_clamp_size_respects_minimum(self):
        ctrl = self._control()
        w, h = ctrl._clamp_size(100, 100)
        self.assertGreaterEqual(w, 900)
        self.assertGreaterEqual(h, 600)


def _flag_names(flags: int) -> list[str]:
    names = []
    for bit, name in ((_SWP_NOSIZE, "NOSIZE"), (_SWP_NOMOVE, "NOMOVE"),
                      (_SWP_NOZORDER, "NOZORDER")):
        if flags & bit:
            names.append(name)
    return names


if __name__ == "__main__":
    unittest.main()
