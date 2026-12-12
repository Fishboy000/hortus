"""把键盘焦点交给嵌在 Tk 窗口里的 WebView2。

两件事都要做，缺一不成：

1. **窗口要成为前台窗口**。键盘消息只送给前台窗口所属线程的焦点窗口。进程从终端
   或别的程序里被拉起时，Windows 默认不把前台身份交给它（前台锁），窗口看得见、
   线程焦点也对，敲键却进不来。表现就是「必须先用鼠标点一下软件页面才能打字」。
2. **线程焦点要落在 Chromium 的控制器窗**（`Chrome_WidgetWin_1`）。Tk 无边框窗
   show 出来时焦点在 TkChild 上；而且光把焦点塞给渲染窗也不够——实测那样
   `document.hasFocus()` 仍是 false，页面一个 keydown 都收不到（见文件末尾记录）。

时序：WebView2 的控件窗口是异步创建的（窗口 map 之后还要等一会儿），所以
`grab` 用 root.after 轮询几轮，直到窗口真的在前台、且焦点落在 Chromium 窗口上。
"""

from __future__ import annotations

import logging
import sys

logger = logging.getLogger(__name__)

_WIN = sys.platform == "win32"
RETRY_MS = 120
RETRIES = 25
FORCE_TRIES = 8                          # ≈1s 内强硬抢前台，之后只校验不抢
_GA_ROOT = 2
# 顺序是实测出来的，别凭直觉调换（见文件末尾的实测记录）：
# 给 Chrome_WidgetWin_1（控制器）→ 页面 document.hasFocus() 变 true，键盘事件正常派发；
# 给 Chrome_RenderWidgetHostHWND（渲染窗）→ Win32 看着对，但 Chromium 认为自己没焦点，
# keydown 一个都不来。渲染窗只作为退路。
_INPUT_RANK = {"Chrome_WidgetWin_1": 0, "Chrome_RenderWidgetHostHWND": 1}
_SW_SHOW = 5
_SWP_IJ = 0x0001 | 0x0002                 # SWP_NOSIZE | SWP_NOMOVE
_SWP_IJZ = _SWP_IJ | 0x0040              # + SWP_SHOWWINDOW
_HWND_TOPMOST = -1
_HWND_NOTOPMOST = -2

if _WIN:
    import ctypes
    import ctypes.wintypes as _wt

    _ENUM_PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, _wt.HWND, _wt.LPARAM)

    class _GuiThreadInfo(ctypes.Structure):
        """GUITHREADINFO：拿线程级的焦点窗口。GetFocus 只在前台时有值，
        启动瞬间窗口常还没被激活，用它判断会误判成「没成功」而一直重试。"""

        _fields_ = [("cbSize", _wt.DWORD), ("flags", _wt.DWORD),
                    ("hwndActive", _wt.HWND), ("hwndFocus", _wt.HWND),
                    ("hwndCapture", _wt.HWND), ("hwndMenuOwner", _wt.HWND),
                    ("hwndMoveSize", _wt.HWND), ("hwndCaret", _wt.HWND),
                    ("rcCaret", _wt.RECT)]


def _focus_of(hwnd: int) -> int:
    """hwnd 所在线程当前的键盘焦点窗口（0 = 没有）。"""
    user32 = ctypes.windll.user32
    tid = int(user32.GetWindowThreadProcessId(hwnd, ctypes.byref(_wt.DWORD())))
    info = _GuiThreadInfo()
    info.cbSize = ctypes.sizeof(_GuiThreadInfo)
    if not user32.GetGUIThreadInfo(tid, ctypes.byref(info)):
        return 0
    return int(info.hwndFocus or 0)


def _input_window(top: int) -> int:
    """在顶层窗口的后代里找该拿焦点的 Chromium 窗口；找不到返回 0。

    优先控制器 `Chrome_WidgetWin_1`——它要收到 WM_SETFOCUS 才会告诉 Chromium
    「你有焦点了」，然后页面里的 keydown 才会来。
    """
    best = [0, len(_INPUT_RANK)]

    def visit(hwnd, _param):
        name = ctypes.create_unicode_buffer(128)
        ctypes.windll.user32.GetClassNameW(hwnd, name, 128)
        rank = _INPUT_RANK.get(name.value)
        if rank is not None and rank < best[1]:
            best[0], best[1] = int(hwnd), rank
        return True

    ctypes.windll.user32.EnumChildWindows(top, _ENUM_PROC(visit), 0)
    return best[0]


def _focused_ok(top: int) -> bool:
    """线程焦点是否已经落在 Chromium 的某个窗口上（控制器或渲染窗都算）。"""
    hwnd = _focus_of(top)
    if not hwnd:
        return False
    name = ctypes.create_unicode_buffer(128)
    ctypes.windll.user32.GetClassNameW(hwnd, name, 128)
    return name.value in _INPUT_RANK


def _foreground() -> int:
    return int(ctypes.windll.user32.GetForegroundWindow() or 0)


def _attach_and_take(top: int) -> None:
    """临时挂到当前前台线程的输入队列上，借它的前台身份抢窗口。"""
    user32 = ctypes.windll.user32
    fg = _foreground()
    if not fg:
        return
    fg_tid = int(user32.GetWindowThreadProcessId(fg, ctypes.byref(_wt.DWORD())))
    me = int(ctypes.windll.kernel32.GetCurrentThreadId())
    if not fg_tid or fg_tid == me:
        return
    user32.AttachThreadInput(me, fg_tid, True)
    try:
        user32.SetForegroundWindow(top)
        user32.SetActiveWindow(top)
    finally:
        user32.AttachThreadInput(me, fg_tid, False)


def _activate(top: int) -> bool:
    """把窗口顶到前台；三轮由轻到重，前两轮不闪。

    进程被别的程序拉起时没有前台权限，SetForegroundWindow 会静默失败——
    它只返回 bool，但真正的判据是「之后 GetForegroundWindow 是不是它」。
    """
    user32 = ctypes.windll.user32
    if _foreground() == top:
        return True
    user32.ShowWindow(top, _SW_SHOW)
    user32.SetForegroundWindow(top)
    if _foreground() == top:
        return True
    _attach_and_take(top)
    if _foreground() == top:
        return True
    # 最后手段：短暂置顶一次。会闪一下，但它几乎总能让 SetForegroundWindow 成功
    user32.SetWindowPos(top, _HWND_TOPMOST, 0, 0, 0, 0, _SWP_IJZ)
    user32.SetWindowPos(top, _HWND_NOTOPMOST, 0, 0, 0, 0, _SWP_IJ)
    user32.SetForegroundWindow(top)
    return _foreground() == top


def focus_webview(hwnd: int, force: bool = True) -> bool:
    """让窗口到前台并把焦点设到 WebView2；两者都成了才算成功。

    force=False 只校验前台、不强抢——给 grab 的后续轮次用，免得用户刚启动就切走
    时窗口被一直拽回来。
    """
    if not _WIN:
        return True
    if not hwnd:
        return False
    user32 = ctypes.windll.user32
    # 传进来的可能是 Tk 的子窗口，枚举要从顶层窗口开始才看得到 Chromium 那一支
    top = int(user32.GetAncestor(hwnd, _GA_ROOT) or hwnd)
    target = _input_window(top)
    if not target:
        return False
    front = _activate(top) if force else _foreground() == top
    if not front:
        return False
    user32.SetActiveWindow(top)
    user32.SetFocus(target)
    return _focused_ok(top)


def grab(root, hwnd: int, is_closed, tries: int = 0) -> None:
    """轮询到「窗口在前台 + 焦点在控件」为止；窗口先关掉就静默退出。"""
    if is_closed() or tries >= RETRIES:
        return
    if focus_webview(hwnd, force=tries < FORCE_TRIES):
        return
    try:
        root.after(RETRY_MS, lambda: grab(root, hwnd, is_closed, tries + 1))
    except Exception as exc:                       # noqa: BLE001 - 窗口已销毁
        logger.debug("窗口销毁后停止抢焦点：%s", exc)

# ---------------- 实测记录（2026-11-02，别凭直觉改回来） ----------------
# 真实 Tk 宿主 + 真 WebView2 + 真 keybd_event，看页面里 keydown 计数与 #lgPwd.value：
#
#   做法                                         keydown  输入框    document.hasFocus()
#   ① SetFocus(Chrome_RenderWidgetHostHWND)      0        空        false   ← 看着对，实际不收键
#   ② SetFocus(Chrome_WidgetWin_1)               4        "bb"      true    ← 正解
#   ③ 再从 ② 改成 SetFocus(渲染窗)                4（不增） "bb"     false   ← 一改就废
#   ④ 鼠标点一下页面（与用户的操作等价）            正常      "bbdd"    true
#
# 结论：焦点给控制器（CW1），由它去通知 Chromium，页面才有焦点；给渲染窗只是把
# Win32 的焦点链摆对，Chromium 自己不认。这就是「焦点显示正确却打不进字」的原因。
