"""每轮注入：状态块放在哪、放了什么，深聊怎么改范围，回查对话算不算「检索过」。

2026-11-19 用户报四件事都落在这层：
① 深聊下不主动检索（范围里没有人格库 + 暗号被压缩吃掉）；
② 计划假提交、提交后没有明确回执；
③ 通过执行后它不知道（回执埋在 system_prompt 开头，被当背景）；
④ 不知道用户正开着哪一页。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import CONFIG
from app.core import ai_guard
from app.core.agent import GARDENER
from app.core.models import Node
from app.data.ai_conversations import AiConversationStore
from app.data.ai_store import AiChatStore
from app.services.ai_service import AIService

AGENT = "gardener"
OPS = ('{"title":"挪三条","ops":[{"kind":"add_tag","node_id":1,'
       '"tag":"情绪","reason":"三条都在情绪下"}]}')
CREATE_OPS = ('{"title":"新建","ops":[{"kind":"create_node","name":"周末计划",'
              '"type":"note","text":"早上跑步","reason":"用户要求新建并写入"}]}')
DEEP = ("现在进入贤者时间，这个时间下你当一个理性的知心朋友陪我向内探索，"
        "先不用做整理动作，和我一起聊聊。")


def _node(node_id: int, name: str, parent: int | None = None) -> Node:
    return Node(id=node_id, name=name, parent_id=parent)


class _Repo:
    def __init__(self, nodes):
        self._nodes = nodes

    def all(self):
        return self._nodes


class _NodeService:
    def get_stats(self):
        return {"nodes": 3, "content_nodes": 2}


class _Gardener:
    def __init__(self, nodes, plans=None):
        self.repo = _Repo(nodes)
        self.node_service = _NodeService()
        self.plans = list(plans or [])
        self.scopes = []

    def resolve_scope(self, scope):
        self.scopes.append(scope)
        return {1, 2, 3}, "全库（3 个节点）"

    def recent_plans(self, with_session: bool = False):
        return list(self.plans)

    def build_plan(self, agent_id, ops, scope, meta):
        return {"id": "gp-new", "title": meta.get("title"), "ops": [{"id": 1}],
                "rejects": [], "scope_text": "全库（3 个节点）", "status": "pending"}

    def drop_plan(self, plan_id):
        raise AssertionError("不该走到丢计划这条分支")


class _Config:
    def credentials(self, defaults):
        return {"api_key": "", "base_url": defaults["base_url"],
                "model": defaults["model"]}


class _Client:
    def chat(self, messages, tools):
        return {"content": "好", "tool_calls": []}


class _Service(AIService):
    """只搭到能用 _setup / _dispatch_tool，不起线程、不出网络。"""


def _row(role: str, text: str, **extra) -> dict:
    row = {"ts": "2026-11-19T10:00:00", "session": "s1", "agent_id": AGENT,
           "role": role, "text": text}
    row.update(extra)
    return row


class _Base(unittest.TestCase):
    nodes = [_node(1, "根"), _node(2, "人格库", 1), _node(3, "小葵花", 2)]

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.store = AiConversationStore(root / "conv")
        self.chat = AiChatStore(root / "ai_chat.jsonl")
        self.store.create("s1")
        self.gardener = _Gardener(self.nodes)
        self.service = _Service(_Config(), self.chat, self.gardener,
                                lambda creds, timeout: _Client())
        self.service.conversations = self.store

    def tearDown(self):
        self._tmp.cleanup()

    def job(self, text="在吗", at=0):
        return {"id": "j", "session": "s1", "agent_id": AGENT, "text": text,
                "steps": [], "plan": None, "read_calls": 0, "at": at,
                "seen_node_ids": set(), "seen_att_ids": set(), "result": None}

    def setup_messages(self, **kwargs):
        job = self.job(**kwargs)
        _, _, messages, _, _, _ = self.service._setup(
            job, GARDENER, {"mode": "current", "ids": [3]})
        return job, messages


class TestStateInjection(_Base):
    def test_state_block_is_the_last_system_before_user(self):
        _, messages = self.setup_messages()
        self.assertEqual(messages[-1]["role"], "user")
        self.assertEqual(messages[-2]["role"], "system")
        self.assertTrue(messages[-2]["content"].startswith("【当前状态】"))
        self.assertIn("范围：全库", messages[-2]["content"])

    def test_focus_is_named_by_path_and_id(self):
        """他在看哪一页：只告知位置，不附加要求。"""
        _, messages = self.setup_messages(at=3)
        self.assertIn("他正开着这一页：根 / 人格库 / 小葵花（id 3）",
                      messages[-2]["content"])

    def test_unknown_focus_is_silent(self):
        _, messages = self.setup_messages(at=999)
        self.assertNotIn("他正开着", messages[-2]["content"])

    def test_executed_plan_is_announced_as_a_change(self):
        """用户点完执行发生在两轮之间：下一轮必须明说「变了」，否则它当没落地。"""
        self.store.append("s1", _row("user", "把这三条挪一下"))
        self.store.append("s1", _row("assistant", "计划 gp-1 已提交",
                                     plan_id="gp-1", plan_status="pending"))
        self.gardener.plans = [{"id": "gp-1", "title": "挪三条", "status": "executed",
                                "session": "s1", "agent_id": AGENT,
                                "executed_op_ids": [1, 2, 3], "apply_errors": []}]
        _, messages = self.setup_messages()
        block = messages[-2]["content"]
        self.assertIn("gp-1", block)
        self.assertIn("已执行", block)
        self.assertIn("变化：", block)

    def test_folded_history_points_at_recall(self):
        for index in range(6):
            self.store.append("s1", _row("user", f"第 {index} 句"))
            self.store.append("s1", _row("assistant", f"答 {index}"))
        with patch.dict(CONFIG, {"ai_history_messages": 4}):
            _, messages = self.setup_messages()
        self.assertIn("已折叠", messages[-2]["content"])
        self.assertIn("recall_history", messages[-2]["content"])


class TestDeepChat(_Base):
    def test_deep_mark_forces_full_library_scope(self):
        """深聊固定全库：人格库在根目录，跟着当前节点收窄就查不到「他这个人」。"""
        self.store.append("s1", _row("user", DEEP))
        self.store.append("s1", _row("assistant", "嗯，我在。"))
        _, messages = self.setup_messages()
        self.assertEqual(self.gardener.scopes[-1], {"mode": "all", "ids": []})
        self.assertIn("深聊：开着", messages[-2]["content"])

    def test_deep_mark_in_summary_still_counts(self):
        """暗号被压进梗概之后仍算深聊：只认 user 行时，聊长一点状态就凭空消失。"""
        self.store.append("s1", _row("user", "更早的话"))
        rows = [{"role": "summary", "text": "【当前模式】贤者时间（深聊）", "upto": 0}]
        with patch.object(type(self.store), "read", return_value=rows):
            self.service.compact = _Compact()
            _, messages = self.setup_messages()
        self.assertIn("深聊：开着", messages[-2]["content"])

    def test_switch_off_keeps_the_chosen_scope(self):
        self.store.append("s1", _row("user", DEEP))
        with patch.dict(CONFIG, {"ai_deep_scope_all": False}):
            self.setup_messages()
        self.assertEqual(self.gardener.scopes[-1], {"mode": "current", "ids": [3]})

    def test_normal_chat_keeps_the_chosen_scope(self):
        self.store.append("s1", _row("user", "把这三条挪一下"))
        self.setup_messages()
        self.assertEqual(self.gardener.scopes[-1], {"mode": "current", "ids": [3]})


class _Compact:
    def context(self, raw):
        return "【当前模式】贤者时间（深聊）", []


class TestCompanionDetection(unittest.TestCase):
    """深聊判定认哪些行：暗号被压进梗概之后仍要算，别处出现这两个字不算。"""

    def test_mark_in_a_user_row_counts(self):
        self.assertTrue(ai_guard.in_companion([{"role": "user", "content": DEEP}]))

    def test_mark_inside_the_summary_counts(self):
        """压缩一轮之后原文没了，只剩梗概里那一行【当前模式】。"""
        rows = [{"role": "system",
                 "content": "【本会话前情梗概】\n【当前模式】贤者时间（深聊）"}]
        self.assertTrue(ai_guard.in_companion(rows))

    def test_state_block_is_not_a_mark(self):
        """状态块里写着「深聊」二字，但它不是暗号：不然普通对话也会被判定成深聊。"""
        rows = [{"role": "system", "content": "【当前状态】\n- 深聊：开着"}]
        self.assertFalse(ai_guard.in_companion(rows))

    def test_assistant_quoting_the_mark_does_not_count(self):
        rows = [{"role": "assistant", "content": "你刚才说的「贤者时间」我记着"}]
        self.assertFalse(ai_guard.in_companion(rows))


class TestRecallTool(_Base):
    def test_recall_does_not_count_as_library_read(self):
        """回查对话不算「检索过」：否则 propose_plan 的先检索要求会被它糊弄过去。"""
        self.store.append("s1", _row("user", "小葵花上周回来了"))
        job = self.job()
        service = self.service
        ctx = {"job": job, "allowed": {1, 2, 3}, "scope": {},
               "profile": GARDENER}
        out = service._call_tool(ctx, {"name": "recall_history",
                                       "arguments": '{"q":"小葵花"}'})
        self.assertEqual(out["total"], 1)
        self.assertEqual(job["read_calls"], 0)
        blocked = service._call_tool(ctx, {"name": "propose_plan",
                                           "arguments": OPS})
        self.assertIn("还没有调用任何检索工具", blocked["error"])

    def test_plan_result_carries_an_explicit_state(self):
        """提交成功必须回一句「已提交、还没生效」，它才不会当成已经改好了。"""
        job = self.job()
        job["read_calls"] = 1
        out = self.service._call_tool(
            {"job": job, "allowed": {1}, "scope": {}, "profile": GARDENER},
            {"name": "propose_plan", "arguments": OPS})
        self.assertEqual(out["plan_id"], "gp-new")
        self.assertIn("已提交", out["state"])
        self.assertIn("还没有任何改动生效", out["state"])

    def test_create_only_plan_skips_retrieval_gate(self):
        """纯新建没有任何既有 id：不该被「先检索」挡住，否则新建并写入会被打断。"""
        job = self.job()
        out = self.service._call_tool(
            {"job": job, "allowed": {1}, "scope": {}, "profile": GARDENER},
            {"name": "propose_plan", "arguments": CREATE_OPS})
        self.assertEqual(out.get("plan_id"), "gp-new")
        self.assertEqual(job["read_calls"], 0)


if __name__ == "__main__":
    unittest.main()
