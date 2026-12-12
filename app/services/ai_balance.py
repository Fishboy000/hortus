"""余额查询服务：给桌宠的「报余额」事件用（2026-12-10）。

只做两件事：拿 `AIService` 的同一份凭据走 `ChatClient.balance()`、做 60s 缓存。

独立成文件的原因：`ai_service.py` 已贴 400 行红线；余额又不是对话链路的一部分，
它是一条旁路——查失败绝不能影响闲聊，所以也不必挂在 AIService 的状态机上。
`client_factory` / `credentials` 由 bootstrap 注入（R3，不 import 其它 service）。
"""

from __future__ import annotations

import threading
import time

BALANCE_TTL_SEC = 60


class AiBalance:
    def __init__(self, client_factory, credentials, ttl: float = BALANCE_TTL_SEC):
        self.client_factory = client_factory
        self.credentials = credentials
        self.ttl = ttl
        self._cache: dict | None = None
        self._at = 0.0
        self._lock = threading.Lock()

    def get(self) -> dict:
        """回 `{available,currency,total,granted,topped_up,checked_at}`。

        `checked_at` 是 Unix 秒，前端拿它判断这份数有多旧；60s 内重复查直接回缓存，
        桌宠的概率事件再密也打不穿接口。
        """
        now = time.time()
        with self._lock:
            if self._cache and now - self._at < self.ttl:
                return dict(self._cache)
        client = self.client_factory(self.credentials(), timeout=15, retries=1)
        info = client.balance()
        info["checked_at"] = int(now)
        with self._lock:
            self._cache = info
            self._at = now
        return dict(info)
