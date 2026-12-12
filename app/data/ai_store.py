"""园丁的三种运行时文件（都不进备份）：

- `ai_config.json`：base_url / model / api_key。含密钥，只落 data/。
- `ai_chat.jsonl`：会话流水，追加写。是缓存不是资产，可清空。
- `ai_plans.json`：计划与撤销快照。**必须跨重启存活**，否则重启后就撤不回来。

为什么独立成文件而不进 garden.json：备份的核心只含三个数据文件（DATA_NAMES），
对话与计划写进去会让备份膨胀，还会把笔记摘要和密钥带出去。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

from app.config import CONFIG
from app.data.json_store import atomic_write, load_json

logger = logging.getLogger(__name__)

BLOCKED_KEY = "blocked_node_ids"


def clean_blocked(value) -> list[int]:
    """屏蔽节点 id：只留正整数、去重、守 `ai_scope_max_ids` 上限。

    模型 / 前端传来的可能是字符串 id、混着脏值，也可能超量；写盘前一律收口，
    免得后端每次 resolve_scope 都要重新洗一遍。
    """
    if not isinstance(value, (list, tuple)):
        return []
    ids: list[int] = []
    for item in value:
        if isinstance(item, bool):
            continue
        try:
            num = int(item)
        except (TypeError, ValueError):
            continue
        if num > 0 and str(num) == str(item).strip() and num not in ids:
            ids.append(num)
    return ids[:CONFIG["ai_scope_max_ids"]]


def _now() -> datetime:
    return datetime.now()


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S")


class AiConfigStore:
    """模型配置。save 只覆盖传进来的键，不会把没传的字段清空。"""

    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> dict:
        data = load_json(self.path, {})
        return data if isinstance(data, dict) else {}

    def save(self, patch: dict) -> dict:
        data = self.load()
        for key, value in (patch or {}).items():
            if key == BLOCKED_KEY:           # 数组不能走 str()，否则落盘成字符串
                data[key] = clean_blocked(value)
                continue
            text = "" if value is None else str(value).strip()
            data[key] = text
        atomic_write(self.path, data, 10)
        return data

    def blocked(self) -> list[int]:
        data = self.load().get(BLOCKED_KEY)
        return clean_blocked(data)

    def credentials(self, defaults: dict) -> dict:
        data = self.load()
        return {
            "api_key": data.get("api_key", ""),
            "base_url": (data.get("base_url") or defaults["base_url"]).rstrip("/"),
            "model": data.get("model") or defaults["model"],
        }

    def public(self, defaults: dict) -> dict:
        """给前端看：密钥只报「有没有配」和尾号，绝不回传明文。"""
        creds = self.credentials(defaults)
        key = creds["api_key"]
        return {
            "configured": bool(key),
            "key_hint": ("…" + key[-4:]) if key else "",
            "base_url": creds["base_url"],
            "model": creds["model"],
            BLOCKED_KEY: self.blocked(),
        }


class AiPlanStore:
    """计划存储。写入频率很低（一次对话最多一个计划），用整文件原子写。"""

    def __init__(self, path: Path, keep: int = 20, keep_days: int = 7):
        self.path = Path(path)
        self.keep = keep
        self.keep_days = keep_days

    def all(self) -> list[dict]:
        data = load_json(self.path, {"plans": []})
        plans = data.get("plans") if isinstance(data, dict) else []
        return [p for p in (plans or []) if isinstance(p, dict)]

    def get(self, plan_id: str) -> dict | None:
        for plan in self.all():
            if plan.get("id") == plan_id:
                return plan
        return None

    def add(self, plan: dict) -> None:
        plans = [p for p in self.all() if p.get("id") != plan.get("id")]
        plans.append(plan)
        atomic_write(self.path, {"plans": plans}, 10)

    def update(self, plan: dict) -> None:
        self.add(plan)

    def drop(self, plan_id: str) -> None:
        """撤掉一个刚生成、但一条可用操作都没有的计划。

        空计划留在文件里会变成一段「点执行什么都没发生」的历史，用户看不出差别。
        """
        plans = [p for p in self.all() if p.get("id") != plan_id]
        atomic_write(self.path, {"plans": plans}, 10)

    def recent(self) -> list[dict]:
        """最近 keep 个计划，但所有 pending 一律保留。

        pending 是用户还没执行的东西，被条数上限挤掉就会在状态里消失、
        「继续上一段」也取不到；宁可列表多几条，也不能让它不可达。
        总条数 = max(keep, pending 数)：pending 先占位，其余用最近计划补足。
        """
        plans = list(reversed(self.all()))
        pending = [p for p in plans if (p.get("status") or "pending") == "pending"]
        count = max(self.keep, len(pending))
        picked = {p.get("id") for p in pending}
        for plan in plans:
            if len(picked) >= count:
                break
            picked.add(plan.get("id"))
        return [p for p in plans if p.get("id") in picked]

    def prune(self) -> int:
        """保留「最近 N 个」且「最近 D 天」的计划。超期的连撤销快照一起消失，
        只剩审计记录（谁在什么时候动过什么）。"""
        cutoff = _now() - timedelta(days=self.keep_days)
        plans = self.all()
        kept: list[dict] = []
        for plan in reversed(plans):                       # 新的在前
            if len(kept) >= self.keep:
                break
            created = _parse(plan.get("created_at"))
            if created is not None and created < cutoff:
                break
            kept.append(plan)
        dropped = len(plans) - len(kept)
        if dropped:
            atomic_write(self.path, {"plans": list(reversed(kept))}, 10)
        return dropped


class AiChatStore:
    """会话流水（JSONL）。读取时只取尾部 limit 行，损坏的行跳过而不是整份报错。"""

    def __init__(self, path: Path):
        self.path = Path(path)

    def append(self, record: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    def recent(self, limit: int | None = 40, agent_id: str = "") -> list[dict]:
        if not self.path.exists():
            return []
        rows: list[dict] = []
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    item = json.loads(line)
                except (ValueError, TypeError):
                    logger.warning("会话流水有一行损坏，已跳过")
                    continue
                if isinstance(item, dict):
                    rows.append(item)
        if agent_id:
            rows = [row for row in rows if row.get("agent_id") == agent_id]
        return rows if limit is None else rows[-limit:]

    def last_ts(self) -> str:
        rows = self.recent(1)
        return rows[0].get("ts", "") if rows else ""

    def clear(self, agent_id: str = "") -> None:
        if not self.path.exists():
            return
        if not agent_id:
            with self.path.open("w", encoding="utf-8") as handle:
                handle.write("")
            return
        kept = [row for row in self.recent(None) if row.get("agent_id") != agent_id]
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as handle:
            for row in kept:
                handle.write(json.dumps(
                    row, ensure_ascii=False, separators=(",", ":")) + "\n")
        tmp.replace(self.path)


def _parse(value) -> datetime | None:
    try:
        return datetime.strptime(str(value), "%Y-%m-%dT%H:%M:%S")
    except (TypeError, ValueError):
        return None
