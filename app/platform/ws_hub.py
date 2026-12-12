"""WebSocket 连接池：把一个连接变成「请求-响应 + 服务端推送」两条通道。

与 pywebview 的 evaluate_js 并列，是 事件总线 → 前端 的另一种落地方式。
业务层仍然只 emit（app/events.py），永远拿不到连接对象。

消息格式（JSON 文本帧）：
    客户端 → 服务端   {"id":"7","m":"nodes_get_tree","p":{...}}
    服务端 → 客户端   {"id":"7","ok":true,"data":...}
                      {"id":"7","ok":false,"error":{"code":...,"message":...}}
    服务端 → 客户端   {"ev":"node:updated","p":{...}}          ← 推送，无 id
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from app.platform.ws_protocol import OP_CLOSE, WsConnection, WsError

logger = logging.getLogger(__name__)


class Hub:
    """连接注册表 + 广播。线程安全：emit 可能来自任意后台线程。"""

    def __init__(self, api):
        self._api = api
        self._peers: set[WsConnection] = set()
        self._lock = threading.RLock()

    # -- 连接生命周期 -----------------------------------------------------
    def serve(self, conn: WsConnection) -> None:
        """在当前线程里跑这条连接的读循环，直到断开。

        http.server 每个连接一个线程，所以这里阻塞是正常的；连接结束线程也就结束。
        """
        with self._lock:
            self._peers.add(conn)
            count = len(self._peers)
        logger.info("ws 已连接，当前 %d 条", count)
        try:
            while True:
                opcode, text = conn.recv_message()
                if opcode == OP_CLOSE or text is None:
                    break
                self._handle(conn, text)
        except WsError as exc:
            logger.debug("ws 断开：%s", exc)
        finally:
            with self._lock:
                self._peers.discard(conn)
                count = len(self._peers)
            logger.info("ws 已断开，剩 %d 条", count)

    def _handle(self, conn: WsConnection, text: str) -> None:
        import json

        try:
            msg = json.loads(text)
        except ValueError:
            conn.send_json({"ok": False, "error": {"code": "BAD_REQUEST",
                                                   "message": "不是合法 JSON"}})
            return
        # 合法 JSON 但不是对象（`[]` / `1` / `"x"`）：以前直接 msg.get 抛 AttributeError，
        # 而 serve() 只捕 WsError —— 读线程带着整条连接崩掉，客户端只看到 1006 断连、
        # 收不到任何错误信封（2026-11-28 体检 P2-23）。协议错误要回信封，不要断连。
        if not isinstance(msg, dict):
            conn.send_json({"ok": False, "error": {"code": "BAD_REQUEST",
                                                   "message": "消息必须是 JSON 对象"}})
            return
        req_id = msg.get("id")
        method = msg.get("m") or ""
        params = msg.get("p") or {}
        if not isinstance(params, dict):
            params = {}
        if method == "ping":                     # 应用层探活，不落 api
            payload: dict[str, Any] = {"ok": True, "data": "pong"}
        else:
            try:
                payload = self._api.invoke(method, params)
            except Exception as exc:             # noqa: BLE001 - 取信于信封，不抛给前端
                logger.exception("ws 调用失败：%s", method)
                payload = {"ok": False, "error": {"code": "BAD_REQUEST",
                                                  "message": str(exc)}}
        out = {"id": req_id}
        out.update(payload)
        try:
            conn.send_json(out)
        except WsError:
            pass

    # -- 广播 -------------------------------------------------------------
    def broadcast(self, event: str, payload: dict | None = None) -> None:
        """给所有连接推一条事件。单个连接写失败只移除它，不影响其余。"""
        dead: list[WsConnection] = []
        with self._lock:
            peers = list(self._peers)
        for conn in peers:
            try:
                conn.send_json({"ev": event, "p": payload or {}})
            except WsError:
                dead.append(conn)
        if dead:
            with self._lock:
                for conn in dead:
                    self._peers.discard(conn)
            logger.info("清理失效 ws 连接 %d 条", len(dead))

    @property
    def peers(self) -> int:
        with self._lock:
            return len(self._peers)
