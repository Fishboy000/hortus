"""退出清理与单例。

原软件的教训：关窗后 TTS / wsl.exe 子进程残留、秒关。
本项目在主线程 finally 里统一走 once 清理，保证幂等。
"""

from __future__ import annotations

import atexit
import logging
import threading

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_done = False
_pending: list[tuple[str, callable]] = []


def register(name: str, fn: callable) -> None:
    """登记一项退出清理。后登记的先执行（栈序）。"""
    _pending.append((name, fn))


def on_shutdown() -> None:
    """幂等清理。可被 atexit 与 finally 重复调用。"""
    global _done
    with _lock:
        if _done:
            return
        _done = True

    for name, fn in reversed(_pending):
        try:
            fn()
        except Exception as exc:                       # noqa: BLE001 - 清理失败不阻断其余
            logger.warning("清理项 %s 执行失败：%s", name, exc)
    _pending.clear()
    logger.info("已退出清理")


atexit.register(on_shutdown)
