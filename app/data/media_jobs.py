"""后台任务注册表：纯内存状态，给前端轮询进度用。

不放磁盘：任务只是「正在跑的一件事」，进程退出即消失，重启后前端重新发起扫描即可。
所有字段更新都走 patch，读走 get，避免多线程直接改同一个 dict。
"""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any


class Registry:
    """线程安全的 job 表。finished 的 job 保留 ttl 秒供前端取结果。"""

    def __init__(self, ttl: int = 600):
        self.ttl = ttl
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}

    def create(self, kind: str, total: int = 0) -> dict:
        now = time.time()
        jid = uuid.uuid4().hex[:12]
        job = {
            "id": jid, "kind": kind, "state": "running", "phase": "准备中",
            "done": 0, "total": total, "percent": 0, "message": "",
            "result": None, "error": "", "created_at": now, "updated_at": now,
        }
        with self._lock:
            self._jobs[jid] = job
            self._prune_locked(now)
        return dict(job)

    def patch(self, jid: str, **fields: Any) -> dict:
        with self._lock:
            job = self._jobs.get(jid)
            if job is None:
                return {}
            job.update(fields)
            job["updated_at"] = time.time()
            return dict(job)

    def get(self, jid: str) -> dict:
        with self._lock:
            job = self._jobs.get(jid)
            return dict(job) if job else {}

    def _prune_locked(self, now: float) -> None:
        stale = [k for k, v in self._jobs.items()
                 if v["state"] != "running" and now - v["updated_at"] > self.ttl]
        for key in stale:
            self._jobs.pop(key, None)
