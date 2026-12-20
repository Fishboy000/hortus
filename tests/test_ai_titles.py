"""会话名：手动改、自动起、读哪一个、什么时候不重解析。

四层取证：谁压过谁（手动 > 自动 > 临时猜）、自动起名的触发与不重复、
改名怎么落盘（role=title 追加行，跟梗概同一套）、列表缓存会不会读到旧值。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import CONFIG
from app.core import ai_compact
from app.data.ai_conversations import TITLE_CHARS, AiConversationStore
from app.errors import AppError
from app.services.ai_compact import AiCompactService

FAST = {"ai_auto_title_messages": 6, "ai_auto_title_rows": 8}


def _row(role: str, text: str, session: str = "s1") -> dict:
    return {"ts": "2026-11-13T10:00:00", "session": session,
            "role": role, "text": text}


class _Client:
    """假模型：记下被问了几次、问了什么；可以指定返回或抛错。"""

    def __init__(self, text: str = "小葵花那件事", boom: Exception | None = None):
        self.text, self.boom, self.calls = text, boom, []

    def chat(self, messages, tools=None):
        self.calls.append(messages)
        if self.boom:
            raise self.boom
        return {"content": self.text}


class TestGuessTitle(unittest.TestCase):
    """没有名字时的临时标题：要跳过套路开场，也不能给空标题。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AiConversationStore(Path(self._tmp.name) / "conv")

    def tearDown(self):
        self._tmp.cleanup()

    def _title(self) -> str:
        return self.store.list()[0]["title"]

    def test_skips_deep_chat_prompt_and_uses_next_meaningful_line(self):
        self.store.append("s1", _row("user", "现在进入贤者时间，这个时间下你当一个理性的知心朋友"))
        self.store.append("s1", _row("assistant", "嗯"))
        self.store.append("s1", _row("user", "遇到过 小葵花"))
        self.assertEqual(self._title(), "遇到过 小葵花")
        self.assertEqual(self.store.list()[0]["title_kind"], "guess")

    def test_skips_too_short_lines(self):
        for text in ("我", "嗯", "是的"):
            self.store.append("s1", _row("user", text))
        self.store.append("s1", _row("user", "在库里面 你没查"))
        self.assertEqual(self._title(), "在库里面 你没查")

    def test_all_short_falls_back_to_longest(self):
        self.store.append("s1", _row("user", "我"))
        self.store.append("s1", _row("user", "是"))
        self.assertEqual(self._title(), "我")

    def test_blank_messages_never_produce_empty_title(self):
        self.store.append("s1", _row("user", "   \n\t "))
        self.assertEqual(self._title(), "新对话")

    def test_long_line_is_clipped_with_ellipsis(self):
        self.store.append("s1", _row("user", "这一段很长很长很长很长的标题要截掉"))
        title = self._title()
        self.assertEqual(len(title), TITLE_CHARS + 1)
        self.assertTrue(title.endswith("…"))


class TestTitleRows(unittest.TestCase):
    """role=title 追加行：谁压过谁，以及改完之后还能不能读回原文。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AiConversationStore(Path(self._tmp.name) / "conv")

    def tearDown(self):
        self._tmp.cleanup()

    def test_manual_beats_auto_and_messages_stay_intact(self):
        self.store.append("s1", _row("user", "原来那句"))
        self.store.set_title("s1", "AI起的", auto=True)
        self.store.set_title("s1", "我改的", auto=False)
        entry = self.store.list()[0]
        self.assertEqual(entry["title"], "我改的")
        self.assertEqual(entry["title_kind"], "manual")
        msgs = [r["text"] for r in self.store.read("s1")
                if r.get("role") in ("user", "assistant")]
        self.assertEqual(msgs, ["原来那句"], "标题是追加行，正文一条都不许动")

    def test_later_auto_title_cannot_override_manual(self):
        self.store.append("s1", _row("user", "内容"))   # 改名只发生在已存在的会话上
        self.store.set_title("s1", "我改的", auto=False)
        self.store.set_title("s1", "AI硬要改", auto=True)
        self.assertEqual(self.store.list()[0]["title"], "我改的")

    def test_blank_title_is_rejected(self):
        self.store.append("s1", _row("user", "内容"))
        with self.assertRaises(ValueError):
            self.store.set_title("s1", "   ")

    def test_title_is_clipped_to_limit(self):
        self.store.append("s1", _row("user", "内容"))
        self.store.set_title("s1", "名" * 100)
        self.assertEqual(len(self.store.list()[0]["title"]), 40)


class TestCleanTitle(unittest.TestCase):

    def test_strips_quotes_and_prefix_and_tail(self):
        for raw in ("「小葵花那件事」", "《小葵花那件事》", "标题：小葵花那件事。",
                    "  小葵花那件事  "):
            self.assertEqual(ai_compact.clean_title(raw), "小葵花那件事", raw)

    def test_caps_length(self):
        self.assertEqual(len(ai_compact.clean_title("名" * 60)), 16)


class TestTitlePrompt(unittest.TestCase):

    def test_asks_for_short_concrete_name_and_recent_lines(self):
        rows = [_row("user" if i % 2 == 0 else "assistant", f"第{i}条") for i in range(20)]
        text = ai_compact.title_prompt(rows)
        self.assertIn("4 到 8 个字", text)
        self.assertIn("具体优于抽象", text)
        self.assertIn("他：第18条", text)
        self.assertNotIn("他：第0条", text, "只喂最近几条，早期的不进提示词")

    def test_skips_title_and_summary_rows(self):
        rows = [_row("user", "正文"), {"role": "title", "text": "旧名字"},
                {"role": "summary", "upto": 1, "text": "旧梗概"}]
        text = ai_compact.title_prompt(rows)
        self.assertNotIn("旧名字", text)
        self.assertNotIn("旧梗概", text)


class TestAutoTitle(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AiConversationStore(Path(self._tmp.name) / "conv")
        self.store.create("s1")
        self.client = _Client()

    def tearDown(self):
        self._tmp.cleanup()

    def _service(self) -> AiCompactService:
        return AiCompactService(self.store, lambda creds: self.client,
                                lambda: {"api_key": "k", "base_url": "u", "model": "m"})

    def _fill(self, count: int) -> None:
        for index in range(count):
            self.store.append("s1", _row("user" if index % 2 == 0 else "assistant",
                                         f"第{index}条消息"))

    def test_not_enough_messages_does_not_call_model(self):
        self._fill(4)
        with patch.dict(CONFIG, FAST):
            self.assertEqual(self._service().maybe_title("s1"), "")
        self.assertEqual(self.client.calls, [])

    def test_names_once_and_marks_auto(self):
        self._fill(6)
        with patch.dict(CONFIG, FAST):
            self.assertEqual(self._service().maybe_title("s1"), "小葵花那件事")
        rows = self.store.read("s1")
        saved = [r for r in rows if r.get("role") == "title"]
        self.assertEqual(len(saved), 1)
        self.assertTrue(saved[0]["auto"])
        self.assertEqual(self.store.list()[0]["title_kind"], "auto")

    def test_never_renames_twice(self):
        self._fill(6)
        service = self._service()
        with patch.dict(CONFIG, FAST):
            service.maybe_title("s1")
            self.assertEqual(service.maybe_title("s1"), "")
        self.assertEqual(len(self.client.calls), 1, "已经有名字就不再问模型")

    def test_manual_title_blocks_auto_naming(self):
        self._fill(6)
        self.store.set_title("s1", "我自己起的")
        with patch.dict(CONFIG, FAST):
            self.assertEqual(self._service().maybe_title("s1"), "")
        self.assertEqual(self.client.calls, [])

    def test_empty_or_broken_reply_writes_nothing(self):
        self._fill(6)
        self.client.text = "   "
        with patch.dict(CONFIG, FAST):
            self.assertEqual(self._service().maybe_title("s1"), "")
        self.assertFalse([r for r in self.store.read("s1") if r.get("role") == "title"])

    def test_model_error_is_swallowed(self):
        self._fill(6)
        self.client.boom = AppError("AI_TIMEOUT", "超时")
        with patch.dict(CONFIG, FAST):
            self.assertEqual(self._service().maybe_title("s1"), "")

    def test_archived_session_is_not_written(self):
        """会话被归档/删掉之后，后台任务不能再 append 出一个幽灵文件。"""
        self._fill(6)
        self.store.archive_session("s1")
        with patch.dict(CONFIG, FAST):
            result = self._service().after_turn("s1", "gardener")
        self.assertEqual(result, {"compact": None, "title": ""})
        self.assertFalse(self.store.exists("s1"), "不许在活动区凭空造出新文件")


class TestListCache(unittest.TestCase):
    """列表缓存：只认 (mtime, size)，文件一动就必须重解析。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AiConversationStore(Path(self._tmp.name) / "conv")
        self.store.create("s1")
        self.store.append("s1", _row("user", "第一句"))

    def tearDown(self):
        self._tmp.cleanup()

    def _spy(self):
        reads = []
        origin = self.store.read

        def wrapper(session, archived=False):
            reads.append(session)
            return origin(session, archived)

        self.store.read = wrapper
        return reads

    def test_second_list_reuses_parse(self):
        reads = self._spy()
        self.store.list()
        self.store.list()
        self.assertEqual(len(reads), 1)

    def test_append_invalidates(self):
        reads = self._spy()
        self.store.list()
        self.store.append("s1", _row("user", "第二句"))
        self.store.list()
        self.assertEqual(len(reads), 2)

    def test_title_change_invalidates(self):
        reads = self._spy()
        self.store.list()
        self.store.set_title("s1", "新名字")
        self.assertEqual(self.store.list()[0]["title"], "新名字")
        self.assertEqual(len(reads), 2)


class TestSearch(unittest.TestCase):
    """跨活动区 / 归档区搜标题与正文，按最近使用排序。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AiConversationStore(Path(self._tmp.name) / "conv")

    def tearDown(self):
        self._tmp.cleanup()

    def test_hits_title_and_body_across_both_zones(self):
        self.store.append("s1", _row("user", "小葵花"))
        self.store.append("s2", _row("user", "别的"))
        self.store.append("s2", _row("assistant", "那天提到中秋的雨"))
        self.store.append("s3", _row("user", "归档那段也说到小葵花"))
        self.store.archive_session("s3")
        hits = self.store.search("小葵花")
        self.assertEqual({item["id"] for item in hits}, {"s1", "s3"})
        self.assertTrue(any(item["archived"] for item in hits))

    def test_body_hit_carries_snippet(self):
        self.store.append("s1", _row("user", "开头一句"))
        self.store.append("s1", _row("assistant", "很长的一段话，中间提到中秋的雨，后面还有"))
        hits = self.store.search("中秋的雨")
        self.assertEqual(len(hits), 1)
        self.assertIn("中秋的雨", hits[0]["snippet"])

    def test_empty_keyword_returns_nothing(self):
        self.store.append("s1", _row("user", "内容"))
        self.assertEqual(self.store.search("   "), [])

    def test_sorted_by_recent_update(self):
        self.store.append("old", _row("user", "共同词", "old"))
        self.store.append("new", _row("user", "共同词", "new"))
        # 把 old 的 mtime 拨早，模拟「很久没用过的那段」
        old_path = self.store._path("old")
        import os
        os.utime(old_path, (1_700_000_000, 1_700_000_000))
        self.assertEqual([item["id"] for item in self.store.search("共同词")],
                         ["new", "old"])


if __name__ == "__main__":
    unittest.main()
