"""AI 助手每轮工具调用的落盘日志（独立文件，不与会话缓存混在一起）。

只记工具名、成败、耗时与参数键名；参数值可能含正文 / 路径，一律不落盘。
超过上限按行滚动截断，避免文件无限增长。
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

from app.core.clock import now_str

logger = logging.getLogger(__name__)

MAX_LINES = 2000


class AiToolLog:
    def __init__(self, path: Path, max_lines: int = MAX_LINES):
        self.path = Path(path)
        self.max_lines = max(1, int(max_lines))
        self._lock = threading.Lock()

    def write(self, meta: dict, tools: list[dict], has_plan: bool) -> None:
        """追加一轮记录；写失败只告警，不拖垮对话任务。"""
        record = {"ts": now_str(), "agent_id": meta.get("agent_id"),
                  "session": meta.get("session"), "job_id": meta.get("id"),
                  "tools": list(tools or []), "has_plan": bool(has_plan)}
        try:
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(record, ensure_ascii=False,
                                           separators=(",", ":")) + "\n")
                self._trim()
        except OSError:
            logger.warning("工具日志写入失败：%s", self.path, exc_info=True)

    def _trim(self) -> None:
        """超过 max_lines 就保留最后 max_lines 行，一次原子替换。"""
        if not self.path.exists():
            return
        lines = self.path.read_text(encoding="utf-8").splitlines()
        if len(lines) <= self.max_lines:
            return
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text("\n".join(lines[-self.max_lines:]) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)
