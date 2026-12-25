"""系统文件夹选择器：只负责弹窗拿路径，不认导出业务。

用 Win32 的 SHBrowseForFolderW 而不是 tkinter：API 请求跑在 HTTP 工作线程里，
Tk 的 filedialog 必须由拥有 Tk 事件循环的那个线程调用，放到请求线程会偶发
「main thread is not in main loop」。Shell 对话框走 COM，工作线程初始化 COM 即可。
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from pathlib import Path

try:
    from ctypes import wintypes
except (ImportError, ValueError):      # 安卓嵌入版没有 wintypes：模块仍须可导入，真调用在非 Win 早退
    class _WinTypesStub:               # 只给下面的结构体字段占位（非 Win 永远不实例化）
        HWND = LPWSTR = LPCWSTR = ctypes.c_void_p
        ULONG = DWORD = BOOL = WPARAM = LPARAM = ctypes.c_void_p

    wintypes = _WinTypesStub

logger = logging.getLogger(__name__)

_BIF_RETURNONLYFSDIRS = 0x00000001
_BIF_EDITBOX = 0x00000010
_BIF_NEWDIALOGSTYLE = 0x00000040

# 对话框初始化完成时收到的消息；此刻才能把它切到指定目录。
# BFFM_SETSELECTIONW = WM_USER + 103，wParam=TRUE 表示 lParam 是路径字符串。
_BFFM_INITIALIZED = 0x0001
_BFFM_SETSELECTIONW = 0x0467


class _BrowseInfo(ctypes.Structure):
    _fields_ = [
        ("hwndOwner", wintypes.HWND),
        ("pidlRoot", ctypes.c_void_p),
        ("pszDisplayName", wintypes.LPWSTR),
        ("lpszTitle", wintypes.LPCWSTR),
        ("ulFlags", ctypes.c_uint),
        ("lpfn", ctypes.c_void_p),
        ("lParam", wintypes.LPARAM),
        ("iImage", ctypes.c_int),
    ]


def pick_directory(title: str = "选择导出目录", initial: str = "") -> str:
    """弹系统「选择文件夹」，返回绝对路径；取消 / 非 Windows / 失败返回空串。

    initial 存在时对话框会**直接打开到该目录**（走 BFFM_INITIALIZED 回调），
    所以调用方可以把「用户最可能想选的那一层」传进来；不存在就退回系统上次位置。
    安卓端没有系统文件夹对话框：直接落到共享目录下的 exports/，让导出可用。
    """
    if os.environ.get("GARDEN_DEVICE_KIND") == "mobile":
        from app.config import CONFIG
        target = Path(CONFIG["export_dir"])
        target.mkdir(parents=True, exist_ok=True)
        return str(target)
    if sys.platform != "win32":
        return ""
    try:
        return _pick_windows(title, initial)
    except Exception:                              # noqa: BLE001 - 弹窗失败不该拖垮接口
        logger.warning("文件夹选择器失败", exc_info=True)
        return ""


def _initial_callback(start: str, user32, keep: list):
    """BFFM_INITIALIZED 一到就把对话框切到 start。

    `keep` 由调用方持有：ctypes 回调与路径缓冲区都必须活到对话框关闭，
    否则 C 侧调回来的就是已回收的对象（进程直接崩，不是抛异常）。
    """
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.UINT,
                               wintypes.LPARAM, wintypes.LPARAM)
    buf = ctypes.create_unicode_buffer(start)

    def on_message(hwnd, msg, lparam, data):
        if msg == _BFFM_INITIALIZED:
            user32.SendMessageW(hwnd, _BFFM_SETSELECTIONW, 1, ctypes.addressof(buf))
        return 0

    callback = proto(on_message)
    keep.extend([callback, buf])
    return callback


def _pick_windows(title: str, initial: str) -> str:
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    ole32 = ctypes.WinDLL("ole32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)

    shell32.SHBrowseForFolderW.argtypes = [ctypes.POINTER(_BrowseInfo)]
    shell32.SHBrowseForFolderW.restype = ctypes.c_void_p
    shell32.SHGetPathFromIDListW.argtypes = [ctypes.c_void_p, wintypes.LPWSTR]
    shell32.SHGetPathFromIDListW.restype = wintypes.BOOL
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    ole32.CoTaskMemFree.restype = None
    # 不声明 argtypes 时整型参数按 int 传，64 位下句柄会被截断。
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                   wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = ctypes.c_ssize_t
    user32.GetForegroundWindow.restype = wintypes.HWND

    hr = ole32.CoInitialize(None)
    owns_com = hr in (0, 1)                        # S_OK / S_FALSE；其他（含模式冲突）不配对
    keep: list = []                                # 防 GC：回调与缓冲区见 _initial_callback
    try:
        start = initial if initial and Path(initial).is_dir() else ""
        display = ctypes.create_unicode_buffer(260)
        info = _BrowseInfo()
        info.hwndOwner = user32.GetForegroundWindow()
        info.pszDisplayName = ctypes.cast(display, wintypes.LPWSTR)
        info.lpszTitle = title
        info.ulFlags = _BIF_RETURNONLYFSDIRS | _BIF_EDITBOX | _BIF_NEWDIALOGSTYLE
        if start:
            info.lpfn = ctypes.cast(_initial_callback(start, user32, keep), ctypes.c_void_p)
        pidl = shell32.SHBrowseForFolderW(ctypes.byref(info))
        if not pidl:
            return ""
        try:
            path = ctypes.create_unicode_buffer(1024)
            if not shell32.SHGetPathFromIDListW(pidl, path):
                return ""
            return path.value or ""
        finally:
            ole32.CoTaskMemFree(pidl)
    finally:
        if owns_com:
            ole32.CoUninitialize()
