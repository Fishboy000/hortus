"""会话梗概与自动起名的模型调用与落盘。

分工：`app/core/ai_compact.py` 决定「要不要压、压哪一段、怎么问、起名怎么写提示」，
这里只做有副作用的两件事——调一次模型、往会话文件追加一行。

失败一律吞掉只记日志：这两件都是锦上添花，挂掉不能让一轮对话跟着失败，
也不能让用户多等——所以调用点在任务终态之后（`AIService._run` 末尾）。
"""

from __future__ import annotations

import logging
import time

from app.config import CONFIG
from app.core import ai_compact
from app.errors import AppError

logger = logging.getLogger(__name__)

MSG_ROLES = ("user", "assistant")


class AiCompactService:
    """构造参数与 `AIService` 同源，但不持有它：避免 service 之间互相 import。"""

    def __init__(self, conversations, client_factory, credentials):
        self.conversations = conversations
        self.client_factory = client_factory
        self.credentials = credentials

    def context(self, rows: list[dict]) -> tuple[str, list[dict]]:
        """给 `AIService._context` 用的原料：梗概正文 + 仍未压缩的消息。"""
        return ai_compact.context_rows(rows)

    def after_turn(self, session: str, agent_id: str) -> dict:
        """一轮结束后的两件后台活：先压梗概，再给还没有名字的会话起名。

        合成一个入口是因为 `ai_service.py` 贴着 400 行红线，那边只该留一行调用。
        开头统一验一次会话还在活动区：这两件都要往文件里追加，若这期间会话被
        归档或删掉，append 会凭空造出一个不属于任何标签的幽灵文件。
        """
        if not session or not self.conversations.exists(session):
            return {"compact": None, "title": ""}
        return {"compact": self.maybe_compact(session, agent_id),
                "title": self.maybe_title(session)}

    def maybe_compact(self, session: str, agent_id: str) -> dict | None:
        """够条件就压一批并追加一行梗概；不满足、失败或空结果都返回 None。"""
        rows = self.conversations.read(session)
        plan = ai_compact.compact_plan(rows)
        if plan is None:
            return None
        batch, covered = plan
        previous = str((ai_compact.latest_summary(rows) or {}).get("text") or "")
        body = self._ask(previous, batch)
        if not body:
            return None
        upto = covered + len(batch)
        self.conversations.append(session, {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "session": session, "agent_id": agent_id,
            "role": ai_compact.SUMMARY_ROLE, "upto": upto, "text": body,
        })
        logger.info("会话梗概已更新 [%s]：覆盖 %d 条 / %d 字", session, upto, len(body))
        return {"upto": upto, "chars": len(body)}

    def maybe_title(self, session: str) -> str:
        """还没有任何名字、且消息够多了，就请模型起一个；返回名字或空串。

        只起一次：已经有了名字（不管手动还是自动）都不再起——
        重起会让标签在用户眼皮底下自己改名，比没有名字更让人摸不着头脑。
        """
        rows = self.conversations.read(session)
        manual, auto = self.conversations.titles(rows)
        if manual or auto:
            return ""
        # 至少得有一条真消息：ai_auto_title_messages 配成 0 时，刚点开的空标签
        # 也会去问一次模型，白白花掉一次调用还起了个不存在的名字。
        total = sum(1 for row in rows if row.get("role") in MSG_ROLES)
        if total < max(1, int(CONFIG["ai_auto_title_messages"])):
            return ""
        name = self._completion(ai_compact.title_prompt(rows), ai_compact.clean_title)
        if not name:
            return ""
        self.conversations.set_title(session, name, auto=True)
        logger.info("会话自动起名 [%s]：%s", session, name)
        return name

    def _ask(self, previous: str, batch: list[dict]) -> str:
        return self._completion(ai_compact.prompt_text(previous, batch),
                                ai_compact.clean_summary)

    def _completion(self, prompt: str, clean) -> str:
        """一次无工具的普通补全。任何异常都按「这轮没做成」处理。"""
        try:
            client = self.client_factory(self.credentials())
            reply = client.chat([{"role": "user", "content": prompt}], [])
        except AppError as exc:
            logger.warning("会话后台任务未完成：%s", exc.message)
            return ""
        except Exception:                       # noqa: BLE001 - 不能影响主流程
            logger.exception("会话后台任务异常")
            return ""
        return clean(reply.get("content") or "")
