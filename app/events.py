"""事件总线：Python → 前端的唯一推送通道。

R5 的关键支撑：业务层需要通知 UI 时只能 emit，绝不直接操作窗口 / 拼 JS 字符串。
bridge 层订阅本总线，统一转 evaluate_js → window.__bus.emit。
"""

from __future__ import annotations

import logging
import threading
from collections import defaultdict
from typing import Any, Callable

logger = logging.getLogger(__name__)

_subscribers: dict[str, list[Callable[[dict], None]]] = defaultdict(list)
_lock = threading.RLock()


def subscribe(name: str, handler: Callable[[dict], None]) -> None:
    """订阅事件。handler 必须线程安全——emit 可能在后台线程被调用。"""
    with _lock:
        _subscribers[name].append(handler)


def unsubscribe(name: str, handler: Callable[[dict], None]) -> None:
    with _lock:
        if handler in _subscribers[name]:
            _subscribers[name].remove(handler)


def emit(name: str, payload: dict | None = None) -> None:
    """发布事件。单个 handler 抛错不影响其余订阅者（但不许静默吞掉：记日志）。"""
    data: dict[str, Any] = payload or {}
    with _lock:
        handlers = list(_subscribers.get(name, ()))
    for h in handlers:
        try:
            h(data)
        except Exception as exc:                       # noqa: BLE001 - 隔离单个订阅者
            logger.exception("事件 %s 的订阅者执行失败: %s", name, exc)


def reset() -> None:
    """仅供测试用：清空全部订阅。"""
    with _lock:
        _subscribers.clear()
