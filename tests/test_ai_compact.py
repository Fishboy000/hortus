"""会话内滚动梗概：早期对话压成一段摘要，注入时排在历史之前。

四层取证：存哪（role=summary 的独立行、append-only）、切哪一段（upto 边界）、
问什么（保留具体人名与判断线）、失败怎么办（模型空/报错都不写、不抛）。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import CONFIG
from app.core import ai_compact
from app.data.ai_conversations import AiConversationStore
from app.data.ai_store import AiChatStore
from app.errors import AppError
from app.services.ai_compact import AiCompactService
from app.services.ai_service import AIService

FAST = {"ai_compact_trigger_chars": 100, "ai_compact_keep_messages": 2,
        "ai_compact_batch_chars": 10000, "ai_compact_summary_chars": 200}


def _row(role: str, text: str, session: str = "s1") -> dict:
    return {"ts": "2026-11-13T10:00:00", "session": session,
            "agent_id": "gardener", "role": role, "text": text}


def _summary(rows: list[dict], upto: int, text: str = "前情") -> list[dict]:
    return rows + [{"ts": "2026-11-13T11:00:00", "session": "s1",
                    "agent_id": "gardener", "role": ai_compact.SUMMARY_ROLE,
                    "upto": upto, "text": text}]


class _Client:
    """假模型：记下被问了几次、问了什么；可以指定返回或抛错。"""

    def __init__(self, text: str = "一段梗概", boom: Exception | None = None):
        self.text, self.boom, self.calls = text, boom, []

    def chat(self, messages, tools=None):
        self.calls.append(messages)
        if self.boom:
            raise self.boom
        return {"content": self.text}


class TestSummaryRows(unittest.TestCase):

    def test_latest_summary_picks_last_and_skips_blank(self):
        rows = _summary([_row("user", "a")], 1, "第一版")
        rows = _summary(rows, 1, "第二版")
        rows = _summary(rows, 1, "   ")
        self.assertEqual(ai_compact.latest_summary(rows)["text"], "第二版")
        self.assertIsNone(ai_compact.latest_summary([_row("user", "a")]))

    def test_message_rows_skips_summary_and_blank(self):
        rows = _summary([_row("user", "a"), _row("assistant", "  "),
                         _row("session", "分界")], 1)
        self.assertEqual([r["text"] for r in ai_compact.message_rows(rows)], ["a"])

    def test_covered_count_rejects_out_of_range(self):
        rows = [_row("user", "a"), _row("assistant", "b")]
        self.assertEqual(ai_compact.covered_count(_summary(rows, 1)), 1)
        self.assertEqual(ai_compact.covered_count(_summary(rows, -3)), 0)
        self.assertEqual(ai_compact.covered_count(_summary(rows, 99)), 0,
                         "upto 越界必须回 0：宁可从头顶重压，也不能把历史当已覆盖")
        bad = rows + [{"role": ai_compact.SUMMARY_ROLE, "upto": "x", "text": "t"}]
        self.assertEqual(ai_compact.covered_count(bad), 0)


class TestContextRows(unittest.TestCase):

    def test_without_summary_returns_everything(self):
        rows = [_row("user", "a"), _row("assistant", "b")]
        summary, messages = ai_compact.context_rows(rows)
        self.assertEqual(summary, "")
        self.assertEqual(len(messages), 2)

    def test_with_summary_splits_at_upto(self):
        rows = _summary([_row("user", "旧1"), _row("assistant", "旧2"),
                         _row("user", "新1")], 2, "梗概正文")
        summary, messages = ai_compact.context_rows(rows)
        self.assertEqual(summary, "梗概正文")
        self.assertEqual([m["text"] for m in messages], ["新1"])

    def test_truncated_file_falls_back_to_full_history(self):
        rows = _summary([_row("user", "只剩一条")], 40, "旧梗概")
        summary, messages = ai_compact.context_rows(rows)
        self.assertEqual(summary, "旧梗概")
        self.assertEqual([m["text"] for m in messages], ["只剩一条"])


class TestCompactPlan(unittest.TestCase):

    def test_returns_none_below_trigger(self):
        rows = [_row("user", "短"), _row("assistant", "也短")]
        with patch.dict(CONFIG, FAST):
            self.assertIsNone(ai_compact.compact_plan(rows))

    def test_keeps_recent_messages_out_of_summary(self):
        rows = []
        for index in range(10):
            rows.append(_row("user" if index % 2 == 0 else "assistant", "x" * 40))
        with patch.dict(CONFIG, FAST):
            batch, covered = ai_compact.compact_plan(rows)
        self.assertEqual(covered, 0)
        self.assertEqual(len(batch), 8, "最近 2 条必须留原文")

    def test_batch_stops_at_char_cap(self):
        rows = [_row("user", "x" * 120) for _ in range(6)]
        conf = dict(FAST, ai_compact_batch_chars=250, ai_compact_keep_messages=1)
        with patch.dict(CONFIG, conf):
            batch, _ = ai_compact.compact_plan(rows)
        self.assertEqual(len(batch), 2, "单批按字数封顶，剩下的下次再压")

    def test_next_round_starts_after_upto(self):
        rows = [_row("user", "x" * 60) for _ in range(8)]
        with patch.dict(CONFIG, FAST):
            first, _ = ai_compact.compact_plan(rows)
            self.assertEqual(len(first), 6)
            marked = _summary(rows, 6)
            self.assertIsNone(ai_compact.compact_plan(marked),
                              "剩下两条都受 keep 保护，不该重复压")
            more = marked + [_row("user", "y" * 60) for _ in range(6)]
            second, covered = ai_compact.compact_plan(more)
        self.assertEqual(covered, 6, "第二轮从 upto 之后接着压，不重头再来")
        self.assertEqual(len(second), 6)


class TestPromptAndClean(unittest.TestCase):

    def test_prompt_carries_previous_block_and_third_person(self):
        text = ai_compact.prompt_text("旧前情",
                                      [_row("user", "我难过"), _row("assistant", "我在听")])
        self.assertIn("【已有前情】\n旧前情", text)
        self.assertIn("他：我难过", text)
        self.assertIn("你：我在听", text)
        self.assertIn("不要写「聊过感情经历」", text)
        for section in ("【他在说什么】", "【当前模式】", "【提到的人与事】",
                        "【已经说定的】", "【没接的话头】", "【我的判断线】"):
            self.assertIn(section, text, "六个小节必须钉死在提示词里，否则会写成流水账")
        self.assertIn("六个小节", text,
                      "节数与文案要一致：少写一节，模型就少交代一件该交代的事")

    def test_mode_section_keeps_deep_chat_alive_after_compaction(self):
        """深聊暗号在第一轮，压进梗概后原文里就没有「贤者时间」了。

        所以梗概必须自己带一格「当前模式」，否则长聊到一半会判成普通对话，
        深聊那半段规则整段失效（2026-11-19 用户报的「深聊也不主动检索」之一）。
        """
        text = ai_compact.prompt_text("", [_row("user", "嗯")])
        self.assertIn("这段对话是不是在「贤者时间」下进行的", text)
        self.assertIn("贤者时间（深聊）", text)
        self.assertIn("别因为后面聊的是整理任务就改回「普通」", text)

    def test_prompt_without_previous_has_no_block(self):
        text = ai_compact.prompt_text("", [_row("user", "嗯")])
        self.assertNotIn("【已有前情】\n", text,
                         "没有上一版梗概时不该留空的前情块（规则句里的提法不算）")

    def test_clean_strips_fence_blank_lines_and_caps(self):
        raw = "```\n第一段\n\n\n第二段\n```"
        self.assertEqual(ai_compact.clean_summary(raw, 200), "第一段\n第二段")
        self.assertEqual(len(ai_compact.clean_summary("字" * 500, 50)), 50)

    def test_clean_falls_back_to_last_complete_section(self):
        body = "【一】" + "甲" * 30 + "\n【二】" + "乙" * 30
        out = ai_compact.clean_summary(body, 50)
        self.assertEqual(out, "【一】" + "甲" * 30,
                         "超长时退到上一个完整小节，断在半句比没有梗概更坏")


class TestCompactService(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "conv"
        self.store = AiConversationStore(self.root)
        self.store.create("s1")
        self.client = _Client()

    def tearDown(self):
        self._tmp.cleanup()

    def _service(self) -> AiCompactService:
        return AiCompactService(self.store, lambda creds: self.client,
                                lambda: {"api_key": "k", "base_url": "u", "model": "m"})

    def _fill(self, count: int = 10) -> None:
        for index in range(count):
            self.store.append("s1", _row("user" if index % 2 == 0 else "assistant",
                                         "x" * 40))

    def test_writes_summary_row_with_upto(self):
        self._fill()
        with patch.dict(CONFIG, FAST):
            result = self._service().maybe_compact("s1", "gardener")
        rows = self.store.read("s1")
        saved = ai_compact.latest_summary(rows)
        self.assertEqual(saved["role"], ai_compact.SUMMARY_ROLE)
        self.assertEqual(saved["text"], "一段梗概")
        self.assertEqual(saved["upto"], 8)
        self.assertEqual(result["upto"], 8)
        self.assertEqual(len(rows), 11, "梗概是追加，原有消息一条不动")

    def test_empty_model_reply_writes_nothing(self):
        self.client.text = "   "
        self._fill()
        with patch.dict(CONFIG, FAST):
            self.assertIsNone(self._service().maybe_compact("s1", "gardener"))
        self.assertIsNone(ai_compact.latest_summary(self.store.read("s1")))

    def test_model_error_is_swallowed(self):
        self.client.boom = AppError("AI_HTTP", "429 余额不足")
        self._fill()
        with patch.dict(CONFIG, FAST):
            self.assertIsNone(self._service().maybe_compact("s1", "gardener"))
        self.assertIsNone(ai_compact.latest_summary(self.store.read("s1")))

    def test_below_trigger_never_calls_model(self):
        self.store.append("s1", _row("user", "很短"))
        with patch.dict(CONFIG, FAST):
            self.assertIsNone(self._service().maybe_compact("s1", "gardener"))
        self.assertEqual(self.client.calls, [])


class TestContextInjection(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "conv"
        self.store = AiConversationStore(self.root)
        self.store.create("s1")
        self.service = AIService(None, AiChatStore(Path(self._tmp.name) / "c.jsonl"),
                                 None, lambda *args: None)
        self.service.conversations = self.store
        self.service.compact = AiCompactService(
            self.store, lambda creds: _Client(), lambda: {})

    def tearDown(self):
        self._tmp.cleanup()

    def test_summary_goes_first_as_system_message(self):
        self.store.append("s1", _row("user", "旧"))
        self.store.append("s1", {"role": ai_compact.SUMMARY_ROLE, "upto": 1,
                                 "text": "他很在意这件事"})
        self.store.append("s1", _row("assistant", "新"))
        context = self.service._context("s1", "gardener")
        self.assertEqual(context[0]["role"], "system")
        self.assertIn("本会话前情梗概", context[0]["content"])
        self.assertIn("他很在意这件事", context[0]["content"])
        self.assertEqual([m["content"] for m in context[1:]], ["新"])

    def test_summary_rows_do_not_reach_history_panel(self):
        self.store.append("s1", _row("user", "问题"))
        self.store.append("s1", {"role": ai_compact.SUMMARY_ROLE, "upto": 1,
                                 "text": "梗概"})
        rows = self.service.history(session_id="s1")
        self.assertEqual([r["role"] for r in rows], ["user"])

    def test_without_summary_context_is_plain_history(self):
        self.store.append("s1", _row("user", "一"))
        self.store.append("s1", _row("assistant", "二"))
        context = self.service._context("s1", "gardener")
        self.assertEqual([m["role"] for m in context], ["user", "assistant"])


if __name__ == "__main__":
    unittest.main()
