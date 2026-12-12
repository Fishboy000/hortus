"""前端异常回传：页面全局错误监听 → POST /__client_log → garden.log。

窗口模式下看不见控制台，「点了没反应」此前没有任何痕迹。这里只收只记：
不进 /api 分派、不持整库锁——报错不该排在库写入后面，更不该因为库锁卡住而丢。
同一条消息 60 秒内只记一次（循环报错 / 多窗口重复上报都不刷屏）。
"""

from __future__ import annotations

import json
import logging
import threading
import time

logger = logging.getLogger(__name__)

CLIENT_LOG_PATH = "/__client_log"
MAX_LOG_BYTES = 64 << 10          # sendBeacon 的上限就是 64KiB，超了必不是正常报文
DEDUP_WINDOW = 60.0
_CAPS = {"kind": 20, "message": 500, "source": 300, "stack": 2000}

_seen: dict[str, float] = {}
_guard = threading.Lock()


def _fresh(key: str, now: float) -> bool:
    """60 秒去重。HTTP 每请求一线程，字典要上锁；顺带清过期键，防无限长。"""
    with _guard:
        if len(_seen) > 256:
            alive = {k: t for k, t in _seen.items() if now - t < DEDUP_WINDOW}
            _seen.clear()
            _seen.update(alive)
        last = _seen.get(key)
        if last is not None and now - last < DEDUP_WINDOW:
            return False
        _seen[key] = now
        return True


def _clip(payload: dict, field: str) -> str:
    return str(payload.get(field) or "")[:_CAPS[field]].strip()


def _bad(handler, message: str) -> None:
    handler._send_json({"ok": False, "error": {"code": "BAD_LOG",
                                               "message": message}}, 400)


def _read_payload(handler) -> dict | None:
    """读报文；不合法就地回 400 并返回 None。"""
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        length = 0
    if length <= 0 or length > MAX_LOG_BYTES:
        # 长度不可信时不读 body（read(-1) 会挂死线程），直接关连接，口径同 receive_cover
        handler.close_connection = True
        _bad(handler, "报文为空或过大")
        return None
    try:
        payload = json.loads(handler.rfile.read(length).decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        _bad(handler, "报文不是 JSON")
        return None
    if not isinstance(payload, dict):
        _bad(handler, "报文必须是对象")
        return None
    return payload


def _log(payload: dict) -> None:
    message = _clip(payload, "message")
    if not message:
        return
    source, kind = _clip(payload, "source"), _clip(payload, "kind") or "error"
    key = f"{kind}|{message}|{source}|{payload.get('line')}"
    if not _fresh(key, time.monotonic()):
        return
    stack = _clip(payload, "stack")
    logger.error("前端异常 [%s] %s（%s:%s:%s）%s", kind, message,
                 source or "?", payload.get("line") or 0,
                 payload.get("col") or 0, f"\n{stack}" if stack else "")


def receive_client_log(handler) -> None:
    """POST /__client_log：body 是 {kind, message, source, line, col, stack}。"""
    payload = _read_payload(handler)
    if payload is None:
        return
    _log(payload)
    handler._send_json({"ok": True})