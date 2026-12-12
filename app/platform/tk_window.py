"""把 Tk 根窗口适配成 WinControl 认的窗口（见 app/platform/win_control.py）。

句柄路径是硬要求：WinControl 用 GetWindowRect/SetWindowPos 并按窗口 DPI 换算，
而 Tk 的 winfo_* 是物理像素、前端 screenX/Y 是逻辑像素，混用会越拖越偏。
Tk 的 winfo_id 经 GetAncestor(GA_ROOT) 正好落到 TkTopLevel 外壳窗口上。

会碰 Tcl 的动作（最小化/最大化/关闭）一律入队交主线程：win_* 来自 HTTP 线程，
跨线程调 Tk 会抛 "main thread is not in main loop"。
"""

from __future__ import annotations

from app.config import CONFIG

GA_ROOT = 2
_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_APPWINDOW = 0x00040000
_SWP = 0x0001 | 0x0002 | 0x0004 | 0x0020      # NOSIZE | NOMOVE | NOZORDER | FRAMECHANGED


def apply_icon(root, icon_path) -> None:
    """把 .ico 挂到 Tk 根窗口：任务栏按钮 / Alt-Tab / 窗口缩略图都读这个 HICON。

    不设的话 Tk 画它自带的羽毛，任务栏上是只蓝羽毛，认不出是 Hortus。
    `iconbitmap(default=...)` 走 WM_SETICON，且对之后新建的 toplevel 一并生效；
    必须在 overrideredirect 之前调用，否则 Tk 重刷窗口属性时会打回羽毛。
    图标缺失或 .ico 读不了只记 warning——不让图标问题挡住启动。
    """
    import logging
    import tkinter as tk
    from pathlib import Path

    log = logging.getLogger(__name__)
    icon = Path(icon_path)
    if not icon.is_file():
        log.warning("应用图标缺失，窗口将用 Tk 默认羽毛：%s", icon)
        return
    try:
        root.iconbitmap(default=str(icon))
    except tk.TclError as exc:
        log.warning("窗口图标设置失败（%s）：%s", icon, exc)


_WM_SETICON = 0x0080
_ICON_SMALL, _ICON_BIG, _ICON_SMALL2 = 0, 1, 2
_GCLP_HICON, _GCLP_HICONSM = -14, -34
_IMAGE_ICON = 1
_LR_LOADFROMFILE = 0x0010
_TASKBAR_ICON_LOGICAL = 24          # Win11 任务栏按钮里图标的逻辑尺寸
_SMALL_ICON_LOGICAL = 16            # 标题栏 / Alt-Tab 小图标
_ICON_API = None                     # False = 初始化失败，None = 还没初始化


def _icon_api():
    """初始化 user32 的图标相关原型（只做一次）。失败返回 None。"""
    global _ICON_API
    if _ICON_API is not None:
        return _ICON_API or None
    import ctypes
    from ctypes import wintypes

    try:
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetAncestor.restype = wintypes.HWND
        u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        u.LoadImageW.restype = wintypes.HANDLE
        u.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                 ctypes.c_int, ctypes.c_int, wintypes.UINT]
        u.SendMessageW.restype = wintypes.LPARAM
        u.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                   wintypes.WPARAM, wintypes.LPARAM]
        u.SetClassLongPtrW.restype = ctypes.c_void_p
        u.SetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        u.GetDpiForSystem.restype = wintypes.UINT
    except (AttributeError, OSError):
        _ICON_API = False
        return None
    _ICON_API = u
    return u


def _slot_size(user32, logical: int) -> int:
    """把「任务栏按钮里图标的逻辑尺寸」换算成物理像素。

    Win11 任务栏按钮的图标是 24px（逻辑），150% 缩放下画成 36px。窗体的
    WM_SETICON 只认句柄里的那张位图，系统会把它缩放到槽位大小——按 32px
    装载再放到 36px 槽里，等于放大 1.125 倍，叶块边缘就糊了。这里直接按
    DPI 算出槽位尺寸，装载同尺寸的帧，保持 1:1。
    """
    try:
        dpi = int(user32.GetDpiForSystem()) or 96
    except (AttributeError, OSError):
        dpi = 96
    return max(8, round(logical * dpi / 96))


def _load_pair(user32, icon) -> tuple[int, int]:
    """按任务栏槽位 / 系统小图标尺寸从 .ico 取两档，返回 (大, 小) 句柄。"""
    big_w = _slot_size(user32, _TASKBAR_ICON_LOGICAL)
    sm_w = _slot_size(user32, _SMALL_ICON_LOGICAL)
    big = user32.LoadImageW(None, str(icon), _IMAGE_ICON, big_w, big_w, _LR_LOADFROMFILE)
    small = user32.LoadImageW(None, str(icon), _IMAGE_ICON, sm_w, sm_w, _LR_LOADFROMFILE)
    return int(big or 0), int(small or 0)


def pin_icon(hwnd: int, icon_path) -> tuple[int, int]:
    """用 WM_SETICON 把 .ico 钉到顶层窗口，返回 (大图标, 小图标) 句柄。

    `wm iconbitmap` 只写窗口类图标，窗口自身的 WM_GETICON 仍是 0（实测主窗口
    WM_GETICON/BIG=0，只有 ClassIcon 命中）。任务栏按钮读窗口图标，读不到就退回
    进程 exe 图标——于是任务栏上是 pythonw.exe 的 Python 蛇。这里补 BIG/SMALL
    两档 WM_SETICON，并把类图标两档补齐，任务栏、Alt-Tab、缩略图都有图可取。

    必须在 map 之后调用：overrideredirect 切换会重建 Tk 外壳窗口，早设的窗口
    图标会随旧窗口丢掉。图标缺失只记 warning，不抛。
    """
    import logging
    from pathlib import Path

    log = logging.getLogger(__name__)
    icon = Path(icon_path)
    if not icon.is_file():
        log.warning("应用图标缺失，任务栏会退回 Python 图标：%s", icon)
        return 0, 0
    user32 = _icon_api()
    if user32 is None:
        log.warning("user32 不可用，跳过任务栏图标：%s", icon)
        return 0, 0
    try:
        root = int(user32.GetAncestor(int(hwnd), GA_ROOT) or hwnd)
        big, small = _load_pair(user32, icon)
        if not (big or small):
            log.warning("图标加载失败：%s", icon)
            return 0, 0
        if big:                                  # 窗口图标优先，类图标兜底
            user32.SendMessageW(root, _WM_SETICON, _ICON_BIG, big)
            user32.SendMessageW(root, _WM_SETICON, _ICON_SMALL2, big)
            user32.SetClassLongPtrW(root, _GCLP_HICON, big)
        if small:
            user32.SendMessageW(root, _WM_SETICON, _ICON_SMALL, small)
            user32.SetClassLongPtrW(root, _GCLP_HICONSM, small)
        return big, small
    except (AttributeError, OSError) as exc:
        log.warning("任务栏图标设置失败（%s）：%s", icon, exc)
        return 0, 0


_CLSID_TASKBARLIST = "56fdf344-fd6d-11d0-958a-006097c9a090"
_IID_ITASKBARLIST = "56fdf342-fd6d-11d0-958a-006097c9a090"


def _add_taskbar_tab(hwnd: int) -> bool:
    """用 ITaskbarList::AddTab 同步登记任务栏按钮，返回是否成功。

    只把扩展样式翻成 WS_EX_APPWINDOW 是不够的：Win11 任务栏异步扫描窗口样式，
    冷启动时窗口刚 map、WebView2 还在加载，扫描常常错过，按钮要等好几秒才出现，
    有时干脆不出现（实测同一份代码冷启动两次，一次有按钮一次没有）。AddTab 是
    同步登记，调用时窗口已经拿到 HICON，按钮当场就能取到图标。
    纯 ctypes 调 COM，不引入 comtypes / pywin32 依赖；失败只记 warning，不抛。
    """
    import ctypes
    import logging
    import uuid
    from ctypes import POINTER, WINFUNCTYPE, byref, c_void_p, wintypes

    log = logging.getLogger(__name__)
    try:
        ole32 = ctypes.WinDLL("ole32", use_last_error=True)
        ole32.CoInitializeEx.argtypes = [c_void_p, wintypes.DWORD]
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoCreateInstance.argtypes = [c_void_p, c_void_p, wintypes.DWORD,
                                           c_void_p, POINTER(c_void_p)]
        ole32.CoCreateInstance.restype = ctypes.c_long
        if ole32.CoInitializeEx(None, 2) not in (0, 1):   # S_OK / S_FALSE
            return False
        guid = lambda s: (ctypes.c_ubyte * 16).from_buffer_copy(
            uuid.UUID(s).bytes_le)                        # noqa: E731
        clsid, iid = guid(_CLSID_TASKBARLIST), guid(_IID_ITASKBARLIST)
        obj = c_void_p()
        hr = ole32.CoCreateInstance(byref(clsid), None, 1, byref(iid), byref(obj))
        if hr or not obj:
            ole32.CoUninitialize()
            log.warning("ITaskbarList 不可用：0x%08X", hr & 0xFFFFFFFF)
            return False
        vtbl = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
        call0 = WINFUNCTYPE(ctypes.c_long, c_void_p)
        call1 = WINFUNCTYPE(ctypes.c_long, c_void_p, wintypes.HWND)
        call0(vtbl[3])(obj)                                # HrInit
        hr = call1(vtbl[4])(obj, hwnd)                     # AddTab
        call0(vtbl[2])(obj)                                # Release
        ole32.CoUninitialize()
        if hr:
            log.warning("AddTab 失败：0x%08X", hr & 0xFFFFFFFF)
        return not hr
    except (AttributeError, OSError, ValueError) as exc:
        log.warning("AddTab 调用异常：%s", exc)
        return False


def show_in_taskbar(hwnd: int) -> None:
    """给 overrideredirect 的 Tk 窗口补一个任务栏入口。

    Tk 给无边框窗口加的是 WS_EX_TOOLWINDOW，任务栏里没有按钮——最小化之后
    就再也点不回来了（实测：窗口缩成屏幕左下角 237×39 的细条，只能杀进程）。
    换成 WS_EX_APPWINDOW 后最小化/还原走任务栏，和普通窗口一致；再调一次
    AddTab 把登记动作从「任务栏异步扫描」变成「此刻同步完成」。
    """
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongW.restype = ctypes.c_long
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    wintypes.UINT]
    root = int(user32.GetAncestor(int(hwnd), GA_ROOT) or hwnd)
    style = user32.GetWindowLongW(root, _GWL_EXSTYLE) & 0xFFFFFFFF
    user32.SetWindowLongW(root, _GWL_EXSTYLE,
                          (style & ~_WS_EX_TOOLWINDOW) | _WS_EX_APPWINDOW)
    # 改扩展样式后要一次 FRAMECHANGED，任务栏才会重新登记这个窗口
    user32.SetWindowPos(root, 0, 0, 0, 0, 0, _SWP)
    _add_taskbar_tab(root)


class _IntPtr:
    """模拟 .NET IntPtr：WinControl 只认 `.ToInt64()`。"""

    __slots__ = ("_hwnd",)

    def __init__(self, hwnd: int) -> None:
        self._hwnd = hwnd

    def ToInt64(self) -> int:
        return self._hwnd


class _Native:
    """模拟 pywebview 的 window.native 形状：`.Handle.ToInt64()`。"""

    __slots__ = ("Handle",)

    def __init__(self, hwnd: int) -> None:
        self.Handle = _IntPtr(hwnd)


class TkWindow:
    def __init__(self, hwnd: int, post, geom: dict) -> None:
        self._hwnd = hwnd
        self._post = post
        self._geom = geom

    @property
    def native(self) -> _Native:
        return _Native(self._hwnd)

    @property
    def title(self) -> str:
        return CONFIG["window"]["title"]

    # 以下四个只在「拿不到句柄」的兜底分支里用到，值取自最近一次 Configure
    @property
    def x(self) -> int:
        return int(self._geom.get("x", 0))

    @property
    def y(self) -> int:
        return int(self._geom.get("y", 0))

    @property
    def width(self) -> int:
        return int(self._geom.get("w", 0))

    @property
    def height(self) -> int:
        return int(self._geom.get("h", 0))

    @property
    def state(self) -> str:
        return "normal"

    def minimize(self) -> None:
        self._post("win", "minimize")

    def maximize(self) -> None:
        self._post("win", "maximize")

    def restore(self) -> None:
        self._post("win", "restore")

    def destroy(self) -> None:
        self._post("win", "close")
