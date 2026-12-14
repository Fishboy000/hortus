"""单实例的启动期闸门：一个命名互斥锁，进程退出自动释放。

为什么单独成文件：`instance.py` 负责读/写标记、判断 pid 与探活，已经贴着
platform 层 200 行红线；锁是另一件事，且必须在 build / 数据加载之前调用，
不能等到 `claim_instance()` 写标记时才拿。

Windows 命名互斥锁是原子的：两个双击即使同一毫秒都读到「没有标记」，也只有
一个能拿到锁。进程被强杀 / 崩溃时系统会关闭句柄并释放锁，不会留下「打不开」
的死锁；标记文件则仍由 `instance.py` 在服务起来后写入，作为窗口地址。
"""

from __future__ import annotations

import ctypes
import hashlib
import logging
import os

from .instance import instance_file

logger = logging.getLogger(__name__)

_lock_handle = None


def _kernel32():
    """配置过参数类型的 kernel32；64 位下不能把 HANDLE 当默认 c_int 传。"""
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL,
                                      wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def _lock_name() -> str:
    """按实例目录生成锁名：演示版 / 测试 GARDEN_HOME 不抢正式版的锁。"""
    raw = str(instance_file()).casefold().encode("utf-8")
    digest = hashlib.sha1(raw).hexdigest()[:20]
    return f"Local\\DigitalGardenV2-{digest}"


def acquire_lock() -> bool:
    """抢启动期闸门；抢到返回 True，已有实例（含正在启动的）返回 False。

    必须在 build / 数据加载之前调用。非 Windows（测试环境）不做互斥，保持可运行。
    """
    global _lock_handle
    if _lock_handle is not None:
        return True
    if os.name != "nt":
        return True
    try:
        kernel32 = _kernel32()
        ctypes.set_last_error(0)                # API 成功时未必清零，先手动清
        handle = kernel32.CreateMutexW(None, False, _lock_name())
        if not handle:
            # 锁 API 自身失败时不把用户挡在门外；宁可退回旧行为。
            logger.warning("单实例锁创建失败：%s，本次按未加锁启动",
                           ctypes.get_last_error())
            return True
        if ctypes.get_last_error() == 183:          # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False
        _lock_handle = handle
        return True
    except Exception as exc:                       # noqa: BLE001 - 锁失败不挡启动
        logger.warning("单实例锁初始化失败：%s，本次按未加锁启动", exc)
        return True


def release_lock() -> None:
    """释放启动期互斥锁；重复调用安全。"""
    global _lock_handle
    handle, _lock_handle = _lock_handle, None
    if handle is None:
        return
    try:
        _kernel32().CloseHandle(handle)
    except Exception as exc:                       # noqa: BLE001 - 退出清理不抛
        logger.debug("释放单实例锁失败：%s", exc)
