"""二次启动时把已有的原生窗口叫回前台（最小化则先还原）。

为什么不再用 `FindWindowW(None, 标题)`:Win11 的 shell 会给任务栏按钮建一个
同名的代理窗(类名 `Windows.Internal.Shell.TabProxyWindow`,属于 explorer.exe)。
FindWindow 先撞上它,按 PID 校验不是自己人就返回「找不到」,唤回静默失效
(2026-12-23 实测:真实 TkTopLevel 属于应用进程,FindWindow 返回的却是 explorer 的
代理窗)。所以改成枚举顶层窗口、先按 PID 圈定自己的进程,再在里面按标题优先挑。

还原用 `ShowWindowAsync` 而不是 `ShowWindow`:同步调用会在 ctypes 释放 GIL 时
同步派发 WM_SIZE / WM_ACTIVATE,WebView2 窗口过程回调进 Python 会把线程状态打空
(2026-12-15 最小化崩溃的同一根因)。从 `instance.py` 拆出来:那边是标记与探活,
已经贴着 platform 层 200 行红线,按 PID 找窗并拉前台是另一件事。
"""

from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)

SW_RESTORE = 9
RESTORE_WAIT = 0.6                         # 异步还原等宿主主循环消化
RESTORE_POLL = 0.05
_SWP_IJ = 0x0001 | 0x0002                  # SWP_NOSIZE | SWP_NOMOVE
_SWP_IJZ = _SWP_IJ | 0x0040                # + SWP_SHOWWINDOW
_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2


def _own_windows(pid: int) -> list[tuple[int, str]]:
    """枚举 pid 名下可见且有标题的顶层窗口,返回 [(hwnd, 标题)]。"""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found: list[tuple[int, str]] = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def visit(hwnd, _param):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if int(owner.value) == pid and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, buf, 512)
            if buf.value:
                found.append((int(hwnd), buf.value))
        return True

    user32.EnumWindows(proc(visit), 0)
    return found


def _pick_window(pid: int, title: str) -> int:
    """在自己的顶层窗口里挑目标:标题完全一致的优先,没有就取第一个(标题可能被改过)。"""
    found = _own_windows(pid)
    for hwnd, text in found:
        if text == title:
            return hwnd
    return found[0][0] if found else 0


def _bring_front(user32, hwnd: int) -> None:
    """顶到前台:直接设 → 借当前前台线程的输入队列 → 短暂置顶一次。

    二次启动进程是 explorer 拉起的,通常直接就能设成前台;被前台锁拦住时
    逐级加码(与 win_focus._activate 同一套手感,但这里不能调它:它会同步
    ShowWindow,正是上面要避开的路径)。
    """
    def is_front() -> bool:
        return int(user32.GetForegroundWindow() or 0) == hwnd

    if is_front():
        return
    user32.SetForegroundWindow(hwnd)
    if is_front():
        return
    import ctypes
    from ctypes import wintypes
    fg = int(user32.GetForegroundWindow() or 0)
    fg_tid = int(user32.GetWindowThreadProcessId(
        fg, ctypes.byref(wintypes.DWORD()))) if fg else 0
    me = int(ctypes.windll.kernel32.GetCurrentThreadId())
    if fg_tid and fg_tid != me:
        user32.AttachThreadInput(me, fg_tid, True)
        try:
            user32.SetForegroundWindow(hwnd)
        finally:
            user32.AttachThreadInput(me, fg_tid, False)
        if is_front():
            return
    user32.SetWindowPos(hwnd, _HWND_TOPMOST, 0, 0, 0, 0, _SWP_IJZ)
    user32.SetWindowPos(hwnd, _HWND_NOTOPMOST, 0, 0, 0, 0, _SWP_IJ)
    user32.SetForegroundWindow(hwnd)


def wake_window(pid: int, title: str) -> bool:
    """把某个进程的顶层窗口叫回前台(最小化则先还原)。找不到返回 False。"""
    if not pid or not title:
        return False
    import ctypes
    user32 = ctypes.windll.user32
    hwnd = _pick_window(pid, title)
    if not hwnd:
        return False
    if user32.IsIconic(hwnd):
        show = getattr(user32, "ShowWindowAsync", None) or user32.ShowWindow
        show(hwnd, SW_RESTORE)
        deadline = time.monotonic() + RESTORE_WAIT
        while user32.IsIconic(hwnd) and time.monotonic() < deadline:
            time.sleep(RESTORE_POLL)
    _bring_front(user32, hwnd)
    return True