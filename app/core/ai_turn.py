"""一轮对话的循环骨架：问模型 → 跑工具 → 再问 → 收口。

为什么放 core：它只依赖注入进来的三个动作（问模型 / 跑工具 / 记进度与流水），
不 import 任何 service。搬出来是为了守住 `ai_service` 的体量红线，顺便让
「什么时候停、假提交要不要补一轮」这类分支可以用假客户端单独测。
"""

from __future__ import annotations

import logging

from app.config import CONFIG
from app.core import dsml
from app.errors import AppError

logger = logging.getLogger(__name__)

# 正文写了「计划已提交」可是工具没调过：计划码是照抄历史或编的，用户手上什么都没有。
# 只补一次；第二次还这么说就按事实收尾（调用方会在结果里标 plan_missing）。
_CORRECT_PLAN = (
    "你刚才那条回复里写了「计划已提交」和计划码，但这一轮你并没有调用 propose_plan，"
    "那个计划码不存在，用户手上也没有任何计划。要么现在真的调用 propose_plan 提交，"
    "要么明确说没有提交、还差什么。")

_FINISH = ("工具轮数已到上限。请基于已有结果直接给出结论；"
           "若还差关键信息，明确说缺什么、下一步该查什么；"
           "不要声称没查到，也不要只说「先暂停」。")


class TurnLoop:
    """hooks：step(label, detail) / run_calls(messages, calls, info) /
    log(info) / claimed(text) -> bool。"""

    def __init__(self, client, tools: list, messages: list, hooks: dict):
        self.client = client
        self.tools = tools
        self.messages = messages
        self.hooks = hooks
        self.retried = False

    def run(self) -> tuple[str, bool]:
        """跑到它自己停下（返回 False）或用完轮数（返回 True）。"""
        final = ""
        for round_no in range(CONFIG["ai_max_rounds"]):
            self.hooks["step"]("思考中", f"第 {round_no + 1} 轮")
            info = {"tools": [], "has_plan": False}
            reply = self.client.chat(self.messages, self.tools)
            calls, final, stop = dsml.landing(reply, final)
            self._parsed(reply, calls)
            if stop:
                self.hooks["log"](info)
                if self._retry(final):
                    continue
                return final, False
            self._append(reply)
            self.hooks["run_calls"](self.messages, calls, info)
            self.hooks["log"](info)
        return final, True

    def finish(self, fallback: str) -> str:
        """轮数用完后再给模型一次「不许调工具」的机会，避免停在半句话。

        这是收口兜底：不管是业务错误还是网络中断/响应格式异常，都应退回已有
        兜底文案，绝不能把前面 10 轮工具检索的结果整条打成 INTERNAL。
        """
        self.messages.append({"role": "system", "content": _FINISH})
        try:
            reply = self.client.chat(self.messages, [])
            return dsml.clean(str((reply or {}).get("content") or "").strip()) or fallback
        except AppError:
            return fallback
        except Exception as exc:                       # noqa: BLE001 - 收口轮失败只能退化，不能打断已有结论
            logger.warning("收口轮调用失败，退回已有结果：%s", exc)
            return fallback

    def _retry(self, final: str) -> bool:
        """假提交：它凭印象宣布已提交，实际本轮没有任何计划。补一句事实让它重来。

        用户点「执行」发生在两轮之间，模型看不到；它自己有没有提交，也只能靠
        工具回执确认。在正文里改字会破坏语气，补一句话让它自己重做更可靠。
        """
        if self.retried or not self.hooks["claimed"](final):
            return False
        self.retried = True
        self.hooks["step"]("纠正假提交", "正文说了已提交，本轮没有生成计划")
        self.messages.append({"role": "assistant", "content": final})
        self.messages.append({"role": "system", "content": _CORRECT_PLAN})
        return True

    def _parsed(self, reply: dict, calls: list) -> None:
        if reply.get("dsml_parsed"):
            self.hooks["step"]("解析工具标记", f"从正文恢复 {len(calls)} 个调用")

    def _append(self, reply: dict) -> None:
        calls = reply.get("tool_calls") or []
        self.messages.append({"role": "assistant", "content": reply.get("content") or "",
                              "tool_calls": [{"id": c["id"], "type": "function",
                                              "function": {"name": c["name"],
                                                           "arguments": c["arguments"]}}
                                             for c in calls]})
