"""发送层直角引号强制替换：「」→“”、『』→‘’。

提示词有字节钉死的 hash 基线（test_ai_agents），禁令落在发送层：
result 与历史展示 / 模型上下文都过 plain_quotes，磁盘流水原文不动。
"""

import tempfile
import time
import unittest
from pathlib import Path

from app.core import ai_guard
from app.core.agent import GARDENER
from app.data.ai_store import AiChatStore
from app.services.ai_service import AIService


class TestPlainQuotes(unittest.TestCase):
    def test_corner_pair_becomes_curly(self):
        self.assertEqual(ai_guard.plain_quotes("「示例工程」"), "“示例工程”")

    def test_nested_pair_becomes_single_curly(self):
        self.assertEqual(ai_guard.plain_quotes("「外层『内层』」"), "“外层‘内层’”")

    def test_links_and_curly_quotes_untouched(self):
        text = "见 [[示例工程]] 与 [图](att_1)，他说：“好”。"
        self.assertEqual(ai_guard.plain_quotes(text), text)

    def test_empty_and_none(self):
        self.assertEqual(ai_guard.plain_quotes(""), "")
        self.assertEqual(ai_guard.plain_quotes(None), "")


class _Repo:
    def all(self):
        return []


class _Contents:
    def all_texts(self):
        return {}


class _NodeService:
    contents = _Contents()

    def get_stats(self):
        return {"nodes": 0, "content_nodes": 0}


class _Gardener:
    repo = _Repo()
    node_service = _NodeService()

    def resolve_scope(self, scope):
        return set(), "全库"

    def recent_plans(self, with_session: bool = False):
        return []


class _Config:
    def credentials(self, defaults):
        return {"api_key": "", "base_url": defaults["base_url"],
                "model": defaults["model"]}


class _Client:
    def __init__(self, content):
        self.content = content

    def chat(self, messages, tools):
        return {"content": self.content, "tool_calls": []}


def _service(content, store):
    return AIService(_Config(), store, _Gardener(),
                     lambda creds, timeout: _Client(content))


def _job():
    return {"id": "j", "session": "sess-t", "agent_id": "gardener",
            "text": "你好", "steps": [], "plan": None, "read_calls": 0,
            "seen_node_ids": set(), "seen_att_ids": set(), "result": None}


class TestFinalText(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AiChatStore(Path(self._tmp.name) / "ai_chat.jsonl")

    def tearDown(self):
        self._tmp.cleanup()

    def test_reply_is_sanitized_before_result(self):
        service = _service("找到了「示例工程」，里面有『井沿』。", self.store)
        job = _job()
        service._think(job, GARDENER, {})
        self.assertEqual(job["result"]["text"], "找到了“示例工程”，里面有‘井沿’。")

    def test_honest_rewrite_is_also_sanitized(self):
        service = _service("我翻了记录，没找到相关节点。", self.store)
        job = _job()
        service._think(job, GARDENER, {})
        text = job["result"]["text"]
        self.assertIn("还没去翻", text)
        self.assertNotIn("「", text)
        self.assertNotIn("」", text)

    def test_plain_chat_no_result_is_not_rewritten(self):
        """聊天里一句「没找到」就是「我不知道」，不许换成检索口径的话。

        2026-11-17 用户遇到：他只是在自述「不想干」，园丁回
        「这一轮我没有调用任何检索工具，所以不能说「没查到」。请让我先检索…」，
        他回「继续吧」，又原样回一遍——因为没有关键词可查，兜底也永远满足不了。
        """
        service = _service("这些活我没找到什么合适的说法，就是烦。", self.store)
        job = _job()
        service._think(job, GARDENER, {})
        self.assertIn("就是烦", job["result"]["text"])

    def test_rewritten_line_never_talks_about_its_own_tools(self):
        """兜底得是对用户说的话，不能是自指的命令句（用户被这句卡死过两次）。"""
        service = _service("记录里没找到这个。", self.store)
        job = _job()
        service._think(job, GARDENER, {})
        text = job["result"]["text"]
        self.assertNotIn("检索工具", text)
        self.assertNotIn("请让我先检索", text)
        self.assertNotIn("这一轮", text)

    def test_companion_uses_companion_wording(self):
        """深聊里不该出现任何检索机制的说法，只承认记不清。"""
        service = _service("我翻了记录，没找到。", self.store)
        job = _job()
        job["text"] = "现在进入贤者时间，陪我聊会儿"
        service._think(job, GARDENER, {})
        text = job["result"]["text"]
        self.assertIn("记不清", text)
        self.assertNotIn("翻", text)


class TestHistoryDisplay(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AiChatStore(Path(self._tmp.name) / "ai_chat.jsonl")
        self.service = AIService(None, self.store, None, None)

    def tearDown(self):
        self._tmp.cleanup()

    def _row(self, role, text):
        return {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "session": "sess-t",
                "agent_id": "gardener", "role": role, "text": text}

    def test_assistant_rows_sanitized_user_rows_untouched(self):
        self.store.append(self._row("user", "看看「示例工程」"))
        self.store.append(self._row("assistant", "「示例工程」里有『井沿』"))
        rows = self.service.history(0, "gardener")
        self.assertEqual(rows[0]["text"], "看看「示例工程」")
        self.assertEqual(rows[1]["text"], "“示例工程”里有‘井沿’")

    def test_disk_rows_keep_original(self):
        self.store.append(self._row("assistant", "「示例工程」"))
        self.service.history(0, "gardener")
        self.assertEqual(self.store.recent(None)[0]["text"], "「示例工程」")

    def test_context_gets_sanitized_text(self):
        self.store.append(self._row("assistant", "「示例工程」"))
        context = self.service._context("sess-t", "gardener")
        self.assertEqual(context[0]["content"], "“示例工程”")


if __name__ == "__main__":
    unittest.main()