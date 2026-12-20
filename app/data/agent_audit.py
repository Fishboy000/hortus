"""外部 agent 的写操作流水：append-only JSONL，给管理器看「最近动了什么」。

只记写入 / 导入 / 删除这类会改库的动作，不记读：读一次记一行会把文件刷得
很快，而且管理器真正要复核的是「谁在什么时候写了什么、删了什么」。

文件是旁路状态：不进备份、不参与索引，损坏的行跳过。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

KEEP = 200                 # 管理器只显示最近 20 条，文件保留 200 条足够排查
COMPACT_EVERY = 50         # 每 50 次写入压一次，避免长期运行无限长


class AgentAudit:
    def __init__(self, path: Path, keep: int = KEEP):
        self.path = Path(path)
        self.keep = max(1, int(keep))
        self._writes = 0

    def record(self, action: str, **fields) -> None:
        item = {"at": datetime.now().isoformat(timespec="seconds"),
                "action": str(action or ""), **fields}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
        except OSError:
            logger.warning("外部 agent 流水写入失败", exc_info=True)
            return
        self._writes += 1
        if self._writes % COMPACT_EVERY == 0:
            self.compact()

    def recent(self, limit: int = 20) -> list[dict]:
        limit = max(1, min(int(limit or 20), self.keep))
        rows = self._read()
        return list(reversed(rows[-limit:]))

    def compact(self) -> None:
        rows = self._read()
        if len(rows) <= self.keep:
            return
        keep = rows[-self.keep:]
        try:
            self.path.write_text(
                "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in keep),
                encoding="utf-8")
        except OSError:
            logger.warning("外部 agent 流水压缩失败", exc_info=True)

    def _read(self) -> list[dict]:
        try:
            lines = self.path.read_text("utf-8").splitlines()
        except FileNotFoundError:
            return []
        except OSError:
            logger.warning("外部 agent 流水读取失败", exc_info=True)
            return []
        rows = []
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict):
                rows.append(item)
        return rows