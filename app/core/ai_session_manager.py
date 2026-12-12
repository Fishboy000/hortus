"""园丁会话的选择与生命周期：标签页链路 + 旧流水留档链路。

为什么独立成模块：`app/services/ai_service.py` 长期贴着 400 行红线，会话管理
（列表 / 归档 / 恢复 / 删除 / 历史 / 清空）是完整的一块，搬出来既守住体量，
也让「一个标签一个文件」的数据语义集中在一个地方。

分层上属于 core：不 import 任何 service / data 模块；文件 IO 全由调用方注入的
store（`AiConversationStore` / `AiChatStore`）完成，本模块只决定"读写哪一段"。
"""

from __future__ import annotations

import logging
import time
import uuid

from app.config import CONFIG
from app.core import ai_guard
from app.core.agent import profile_of
from app.errors import AppError

logger = logging.getLogger(__name__)

SESSION_GAP = 12 * 3600           # 距上次消息超过 12 小时就算新会话


def tail_rows(rows: list[dict]) -> list[dict]:
    """带进上下文的那一段：按字符预算从最早弃，最新一条永远保留（旧 → 新）。"""
    kept, total = [], 0
    for row in reversed((rows or [])[-CONFIG["ai_history_messages"]:]):
        if row.get("role") not in ("user", "assistant") or not row.get("text"):
            continue
        if kept and total + len(row["text"]) > CONFIG["ai_history_chars"]:
            break
        kept.append({"role": row["role"], "content": row["text"]})
        total += len(row["text"])
    return kept[::-1]


def _last_planned(rows: list[dict]) -> dict | None:
    """最后一条带计划 id 的助手行：下轮拿它的 plan_status 判断「变了没有」。"""
    for row in reversed(rows or []):
        if row.get("role") == "assistant" and row.get("plan_id"):
            return row
    return None


class SessionManager:
    """挂在 AIService 上，读它的 conversations / chat / _jobs / _lock。

    conversations 为 None 时走旧链路：单一 ai_chat.jsonl + `role=session`
    分界标记；不为 None 时走标签页链路：一个会话一个 JSONL 文件。
    """

    def __init__(self, service):
        self.s = service

    # ---------------- 旧流水链路（整份留档，只读不迁） ----------------
    def legacy_session(self, agent_id: str, force_new: bool = False) -> str:
        rows = self.s.chat.recent(1, agent_id)
        last = rows[-1] if rows else None
        if force_new or last is None or last.get("agent_id") != agent_id:
            return self._new_session()
        try:
            gap = time.time() - time.mktime(time.strptime(
                last.get("ts", ""), "%Y-%m-%dT%H:%M:%S"))
        except (TypeError, ValueError):
            return self._new_session()
        return self._new_session() if gap > SESSION_GAP else str(last.get("session"))

    def _new_session(self) -> str:
        return "sess-" + time.strftime("%Y%m%d-%H%M%S")

    def _fresh_id(self) -> str:
        """标签 id 带随机尾：同一秒连点 ＋ 也不会撞到同一个文件。"""
        return "sess-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]

    # ---------------- 标签页链路 ----------------
    def pick(self, agent_id: str, session_id: str) -> str:
        """决定这一轮消息落在哪个会话：标签页模式由前端指定，不再按 12 小时自动切。"""
        if self.s.conversations is None:
            return self.legacy_session(agent_id)
        sid = str(session_id or "").strip()
        if not sid:
            sid = self._fresh_id()
            self.s.conversations.create(sid)
        elif not self.s.conversations.valid(sid):
            raise AppError("INVALID_ARG", "会话 id 不合法")
        elif self.s.conversations.exists(sid, archived=True):
            raise AppError("INVALID_ARG", "这段对话已归档，先恢复再继续")
        else:
            self.s.conversations.create(sid)      # 幂等：空标签第一条消息时补文件
        return sid

    def _check_id(self, session_id: str) -> None:
        if not self.s.conversations or not self.s.conversations.valid(session_id):
            raise AppError("INVALID_ARG", "会话 id 不合法")

    def _guard_running(self, session_id: str) -> None:
        """归档/删除会搬走文件，正在跑的任务收尾时又会把它写回来，先挡住。"""
        with self.s._lock:
            busy = any(job.get("status") == "running"
                       and job.get("session") == session_id
                       for job in self.s._jobs.values())
        if busy:
            raise AppError("INVALID_ARG", "这段对话还在回复，等它结束再清理")

    def list_sessions(self, keyword: str = "") -> dict:
        if self.s.conversations is None:
            return {"sessions": [], "archived": []}
        word = " ".join(str(keyword or "").split())
        if word:
            # 搜索把两区合成一份结果（每条自带 archived），前端不再按区渲染
            return {"sessions": self.s.conversations.search(word), "archived": []}
        return {"sessions": self.s.conversations.list(),
                "archived": self.s.conversations.list(archived=True)}

    def rename(self, session_id: str, title: str) -> dict:
        """手动改名：追加一行 role=title，之后自动起名再也顶不掉它。"""
        self._check_id(session_id)
        if not self.s.conversations.exists(session_id):
            raise AppError("INVALID_ARG", "这段对话不在活动区，先恢复再改名")
        try:
            entry = self.s.conversations.set_title(session_id, title)
        except ValueError as exc:
            # 空名与「刚被归档」都走这条：出错原因照实说，别统一成「名字不能为空」
            raise AppError("INVALID_ARG", str(exc) or "名字不能为空") from exc
        return {"session": session_id, "entry": entry}

    def archive(self, session_id: str) -> dict:
        self._check_id(session_id)
        self._guard_running(session_id)
        return {"session": session_id,
                "archived": bool(self.s.conversations.archive_session(session_id))}

    def restore(self, session_id: str) -> dict:
        self._check_id(session_id)
        return {"session": session_id,
                "restored": bool(self.s.conversations.restore(session_id))}

    def delete(self, session_id: str, archived: bool = False) -> dict:
        self._check_id(session_id)
        self._guard_running(session_id)
        return {"session": session_id,
                "deleted": bool(self.s.conversations.delete(session_id, archived))}

    def new_session(self, agent_id: str = "") -> dict:
        profile = profile_of(agent_id)
        if self.s.conversations is not None:
            session = self._fresh_id()
            return {"session": session, "agent_id": profile.id,
                    "entry": self.s.conversations.create(session)}
        with self.s._lock:
            running = any(job.get("status") == "running"
                          and job.get("agent_id") == profile.id
                          for job in self.s._jobs.values())
        if running:
            raise AppError("INVALID_ARG", "还有对话在跑，等它结束再新开")
        session = self._new_session()
        self.s.chat.append({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
                            "session": session, "agent_id": profile.id,
                            "role": "session", "text": ""})
        return {"session": session, "agent_id": profile.id}

    @staticmethod
    def _tail_size(limit: int) -> int:
        size = int(limit or CONFIG["ai_history_limit"])
        # 负数会切出 rows[1:] 丢掉最早一条，一律按缺省口径回退
        return CONFIG["ai_history_limit"] if size < 0 else size

    def _paged_rows(self, store, session_id: str) -> list[dict]:
        if not session_id or not store.valid(session_id):
            return []
        active = store.exists(session_id)
        # 同名双区（手工造档或历史残留）时活动区优先，旧档不顶掉正在用的标签
        archived = not active and store.exists(session_id, archived=True)
        return [row for row in store.read(session_id, archived)
                if row.get("role") in ("user", "assistant")]

    def _legacy_rows(self, agent_id: str) -> list[dict]:
        rows = self.s.chat.recent(None, agent_id)
        floor = 0
        for index, row in enumerate(rows):
            if row.get("role") == "session":
                floor = index + 1
        return [row for row in rows[floor:]
                if row.get("role") in ("user", "assistant")]

    def context_rows(self, session_id: str, agent_id: str) -> tuple[str, list[dict]]:
        """注入原料：(前情梗概, 消息行)。标签链路带梗概，旧流水链路没有。

        梗概是会话文件里 `role=summary` 的独立行，这里连同「梗概覆盖到第几条」
        一起交给 `ai_compact` 切成两段，`AIService._context` 只负责尾部截断。
        """
        if self.s.conversations is not None:
            raw = self.s.conversations.read(session_id)
            if self.s.compact is not None:
                return self.s.compact.context(raw)
            return "", [row for row in raw
                        if row.get("role") in ("user", "assistant")]
        rows = [row for row in self.s.history(agent_id=agent_id)
                if row.get("session") == session_id]
        return "", rows

    def live_rows(self, session_id: str, agent_id: str) -> list[dict]:
        """整段会话的问答行，不截断：`recall_history` 与折叠条数都按它算。"""
        if self.s.conversations is not None:
            try:
                rows = self.s.conversations.read(session_id)
            except (OSError, ValueError):
                return []                     # 文件被搬走/损坏时按「没记录」处理
        else:
            rows = [row for row in self._legacy_rows(agent_id)
                    if row.get("session") == session_id]
        return [row for row in rows
                if row.get("role") in ("user", "assistant")
                and str(row.get("text") or "").strip()]

    def window(self, session_id: str, agent_id: str) -> dict:
        """一轮注入的完整原料：梗概、尾部窗口、被折叠条数、最后一条有计划的行。

        `folded` 是「整段会话条数 - 真正带进上下文的条数」，含被梗概吃掉的那部分；
        模型据此知道「更早的要用 recall_history 查」，而不是以为这场对话只有这么长。
        """
        summary, rows = self.context_rows(session_id, agent_id)
        kept = tail_rows(rows)
        live = self.live_rows(session_id, agent_id) or rows
        return {"summary": summary, "messages": kept, "total": len(live),
                "folded": max(0, len(live) - len(kept)),
                "last_assistant": _last_planned(live)}

    def append_turn(self, job: dict, result: dict) -> None:
        """一轮问答落盘。assistant 行记下当时的计划状态，下轮比对「变了没有」。

        流水失败不影响答复，所以吞异常只记日志（原来由 AIService._save 兜）。
        """
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
        plan = result.get("plan") or {}
        base = {"ts": stamp, "session": job["session"], "agent_id": job["agent_id"]}
        rows = [
            {**base, "role": "user", "text": job["text"]},
            {**base, "role": "assistant", "text": result.get("text", ""),
             "plan_id": plan.get("id", ""), "plan_status": plan.get("status", ""),
             "plan_missing": bool(result.get("plan_missing")),
             "error": (job.get("error") or {}).get("message", "")},
        ]
        try:
            for row in rows:
                if self.s.conversations is not None:
                    self.s.conversations.append(job["session"], row)
                else:
                    self.s.chat.append(row)
        except Exception as exc:                       # noqa: BLE001 - 流水不该影响答复
            logger.warning("会话流水写入失败：%s", exc)

    def history(self, limit: int = 0, agent_id: str = "",
                session_id: str = "") -> list[dict]:
        """标签页模式按 session_id 读单个文件；旧模式读最后一段分界标记之后的行。

        旧 ai_chat.jsonl 是只读留档：多对话模式下 history 不再碰它，清空也不删它。
        取哪一段 / 取多少条拆成上面三个小函数，守住圈复杂度红线 10。
        """
        store = self.s.conversations
        rows = (self._paged_rows(store, session_id) if store is not None
                else self._legacy_rows(agent_id))
        return ai_guard.plain_history(rows[-self._tail_size(limit):])

    def clear_history(self, agent_id: str = "") -> dict:
        """旧模式清对话流水；标签页模式下留档只读，清理走 delete。"""
        pid = profile_of(agent_id).id if agent_id else ""
        with self.s._lock:
            running = any(job.get("status") == "running"
                          and (not pid or job.get("agent_id") == pid)
                          for job in self.s._jobs.values())
        if running:
            raise AppError("INVALID_ARG", "还有对话在跑，等它结束再清空")
        if self.s.conversations is None:
            self.s.chat.clear(agent_id)
        return {"cleared": True}
