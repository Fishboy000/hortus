"""在系统文件管理器里定位一个文件：打开所在目录并选中/高亮它。

压缩工具副本、音乐曲目都落在用户不该靠记忆翻的位置。平台差异收在这一层，
别散进 service。返回布尔值让调用方回一句「打不开」——原生调用对 ACL 拒绝
之类不会抛，只能按启动成功与否粗判。
"""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def _bind_windows_protos(shell32, ole32):
    """固定 Shell32/Ole32 原型，返回 (parse, open_select, il_free)；缺导出则 parse 为 None。"""
    import ctypes
    from ctypes import wintypes

    parse = (getattr(shell32, "SHParseDisplayNameW", None)
             or getattr(shell32, "SHParseDisplayName", None))
    open_select = getattr(shell32, "SHOpenFolderAndSelectItems", None)
    il_free = getattr(shell32, "ILFree", None)
    if parse is None or open_select is None:
        return None, None, None

    parse.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p,
                      ctypes.POINTER(ctypes.c_void_p), wintypes.ULONG,
                      ctypes.POINTER(wintypes.ULONG)]
    parse.restype = ctypes.c_long
    open_select.argtypes = [ctypes.c_void_p, wintypes.UINT,
                            ctypes.POINTER(ctypes.c_void_p), wintypes.DWORD]
    open_select.restype = ctypes.c_long
    ole32.CoInitialize.restype = ctypes.c_long
    ole32.CoInitialize.argtypes = [ctypes.c_void_p]
    ole32.CoUninitialize.restype = None
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    ole32.CoTaskMemFree.restype = None
    if il_free is not None:
        il_free.argtypes = [ctypes.c_void_p]
        il_free.restype = None
    return parse, open_select, il_free


def _reveal_windows(target: Path) -> bool:
    """Shell32 SHOpenFolderAndSelectItems：打开父目录并选中文件；失败返回 False 走回退。"""
    import ctypes

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    ole32 = ctypes.WinDLL("ole32", use_last_error=True)
    parse, open_select, il_free = _bind_windows_protos(shell32, ole32)
    if parse is None:
        return False

    # 这条链路要走 Shell COM，工作线程先初始化；S_FALSE 表示已初始化，不配对。
    owns_com = ole32.CoInitialize(None) in (0, 1)
    pidl = ctypes.c_void_p()
    try:
        hr = parse(str(target), None, ctypes.byref(pidl), 0, None)
        if hr < 0 or not pidl:
            return False
        try:
            # cidl=0：pidl 给文件的完整 PIDL；函数打开父文件夹并选中该项。
            return open_select(pidl, 0, None, 0) >= 0
        finally:
            (il_free or ole32.CoTaskMemFree)(pidl)
    finally:
        if owns_com:
            ole32.CoUninitialize()


def _reveal_windows_fallback(target: Path) -> bool:
    """Shell API 不可用时的兜底：explorer /select 命令行。"""
    safe = str(target).replace('"', "")
    subprocess.Popen(f'explorer.exe /select,"{safe}"')
    return True


def _reveal_windows_chain(target: Path) -> bool:
    """Windows 整条链路：Shell API 优先，失败回退 explorer /select。"""
    try:
        if _reveal_windows(target):
            return True
    except (OSError, AttributeError):
        logger.warning("Shell API 定位失败，回退 explorer /select", exc_info=True)
    return _reveal_windows_fallback(target)


def reveal(path) -> bool:
    """打开所在目录并选中该文件；启动失败只记日志并返回 False。"""
    target = Path(path)
    try:
        if sys.platform == "win32":
            return _reveal_windows_chain(target)
        if sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target.parent)])
        return True
    except OSError:
        logger.warning("定位文件失败：%s", target, exc_info=True)
        return False
