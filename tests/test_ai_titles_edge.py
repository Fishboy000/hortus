"""会话名与对话面板 · 边界测试。

只打边界：脏 title 行、手改档里的怪类型、缓存副本与双区同名、搜索的
极限参数与字面量、改名接口的非法入参、自动起名的阈值临界。
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.config import CONFIG
from app.data.ai_conversations import TITLE_LIMIT, AiConversationStore
from app.errors import AppError
from app.services.ai_compact import AiCompactService
from app.services.ai_service import AIService

FAST = {"ai_auto_title_messages": 6, "ai_auto_title_rows": 8}
AGENT = "gardener"


def row(role: str, text, session: str = "s1") -> dict:
    return {"ts": "2026-11-13T10:00:00", "session": session,
            "agent_id": AGENT, "role": role, "text": text}


class _Root(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "conv"
        self.store = AiConversationStore(self.root)

    def raw_append(self, session: str, record: dict) -> None:
        """绕过 store 直接写一行：模拟手改档 / 旧版本留下的记录。"""
        path = self.root / f"{session}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


class TestTitleRowsEdge(_Root):
    """role=title 行的脏数据：空串、null、怪类型、多行手动名。"""

    def test_last_manual_title_wins(self):
        self.store.append("s1", row("user", "正文"))
        for name in ("第一个名", "第二个名", "第三个名"):
            self.store.set_title("s1", name)
        self.assertEqual(self.store.list()[0]["title"], "第三个名")

    def test_title_row_with_null_or_blank_text_is_ignored(self):
        self.store.append("s1", row("user", "遇到过 小葵花"))
        for bad in ({"role": "title", "text": None},
                    {"role": "title", "text": "   "},
                    {"role": "title"},):
            self.store.append("s1", bad)
        entry = self.store.list()[0]
        self.assertEqual(entry["title"], "遇到过 小葵花", "空名字不能顶掉临时标题")
        self.assertEqual(entry["title_kind"], "guess")

    def test_title_with_non_string_text_is_stringified(self):
        self.store.append("s1", row("user", "正文"))
        self.raw_append("s1", {"role": "title", "text": 9527})
        self.assertEqual(self.store.list()[0]["title"], "9527")

    def test_string_auto_flag_is_treated_as_manual(self):
        """手改档里 {"auto": "false"} 不能被当成自动名——宁可保守。"""
        self.store.append("s1", row("user", "正文"))
        self.raw_append("s1", {"role": "title", "text": "手写的名", "auto": "false"})
        entry = self.store.list()[0]
        self.assertEqual(entry["title"], "手写的名")
        self.assertEqual(entry["title_kind"], "manual")

    def test_only_true_marks_auto(self):
        self.store.append("s1", row("user", "正文"))
        self.raw_append("s1", {"role": "title", "text": "模型起的", "auto": True})
        self.assertEqual(self.store.list()[0]["title_kind"], "auto")

    def test_set_title_on_missing_session_refuses(self):
        """不能凭空 append 出一个不属于任何标签的幽灵文件。"""
        with self.assertRaises(ValueError):
            self.store.set_title("sess-missing", "野名字")
        self.assertFalse(self.store.exists("sess-missing"))
        self.assertFalse((self.root / "sess-missing.jsonl").exists())

    def test_set_title_collapses_whitespace(self):
        self.store.append("s1", row("user", "正文"))
        self.store.set_title("s1", "  小葵花\n\n 那件事  ")
        self.assertEqual(self.store.list()[0]["title"], "小葵花 那件事")

    def test_title_exactly_at_limit_is_not_truncated(self):
        self.store.append("s1", row("user", "正文"))
        exact = "名" * TITLE_LIMIT
        self.store.set_title("s1", exact)
        self.assertEqual(self.store.list()[0]["title"], exact)


class TestCacheEdge(_Root):
    """列表缓存：交副本、双区同名、空文件、脏文件名。"""

    def test_returned_entry_is_a_copy(self):
        self.store.append("s1", row("user", "第一句"))
        first = self.store.list()[0]
        first["title"] = "被调用方改掉"
        first["messages"] = 999
        again = self.store.list()[0]
        self.assertEqual(again["title"], "第一句")
        self.assertEqual(again["messages"], 1)

    def test_same_id_in_both_zones_keeps_own_archived_flag(self):
        self.store.append("s1", row("user", "活动区那份"))
        self.store.set_title("s1", "活动的名")
        archived_copy = self.store._path("s1", archived=True)
        archived_copy.parent.mkdir(parents=True, exist_ok=True)
        archived_copy.write_text(
            json.dumps({"role": "user", "text": "归档区那份"}, ensure_ascii=False) + "\n",
            encoding="utf-8")
        active = self.store.list()[0]
        old = self.store.list(archived=True)[0]
        self.assertEqual((active["title"], active["archived"]), ("活动的名", False))
        self.assertEqual((old["title"], old["archived"]), ("归档区那份", True))

    def test_archive_then_list_archived_reparses_flag(self):
        self.store.append("s1", row("user", "要归档的"))
        self.store.list()                       # 先让活动区那份进缓存
        self.assertTrue(self.store.archive_session("s1"))
        entry = self.store.list(archived=True)[0]
        self.assertTrue(entry["archived"])
        self.assertEqual(entry["messages"], 1)
        self.assertEqual(self.store.list(), [])

    def test_empty_file_lists_as_new_chat(self):
        self.store.create("s1")
        entry = self.store.list()[0]
        self.assertEqual(entry["title"], "新对话")
        self.assertEqual(entry["messages"], 0)

    def test_search_skips_dirty_filename(self):
        self.store.append("ok", row("user", "小葵花", "ok"))
        dirty = self.root / "坏 名字.jsonl"
        dirty.write_text(json.dumps({"role": "user", "text": "小葵花"},
                                    ensure_ascii=False) + "\n", encoding="utf-8")
        self.assertEqual([item["id"] for item in self.store.search("小葵花")], ["ok"])


class TestSearchEdge(_Root):
    """搜索：极限 limit、字面量、大小写、片段来源。"""

    def setUp(self):
        super().setUp()
        self.store.append("s1", row("user", "小葵花"))
        self.store.append("s2", row("user", "先聊了别的很多内容，后面才提到小葵花"))
        self.store.append("s3", row("user", "第三个提到小葵花"))

    def test_negative_limit_returns_nothing(self):
        """以前 out[:-1] 会变成「除了最后一条」，等于静默吞掉一条结果。"""
        self.assertEqual(self.store.search("小葵花", -1), [])

    def test_zero_limit_returns_nothing(self):
        self.assertEqual(self.store.search("小葵花", 0), [])

    def test_limit_is_respected(self):
        self.assertEqual(len(self.store.search("小葵花", 2)), 2)

    def test_regex_metacharacters_are_literal(self):
        self.store.append("s4", row("user", "这里真的有 .* 这两个字符"))
        self.assertEqual([item["id"] for item in self.store.search(".*")], ["s4"])
        self.assertEqual(self.store.search("["), [])

    def test_ascii_keyword_is_case_insensitive(self):
        self.store.append("s5", row("assistant", "提到了 NapCat 的配置"))
        self.assertEqual([item["id"] for item in self.store.search("napcat")], ["s5"])

    def test_huge_keyword_does_not_crash(self):
        self.assertEqual(self.store.search("字" * 10000), [])

    def test_title_hit_has_empty_snippet(self):
        self.store.set_title("s1", "小葵花那件事")
        hits = {item["id"]: item for item in self.store.search("小葵花")}
        self.assertEqual(hits["s1"]["snippet"], "", "标题命中不必再给片段")
        self.assertTrue(hits["s2"]["snippet"], "正文命中必须带片段")

    def test_snippet_is_clipped_with_ellipsis_on_both_sides(self):
        long_text = "前" * 60 + "中秋的雨" + "后" * 60
        self.store.append("s6", row("assistant", long_text))
        snippet = [item for item in self.store.search("中秋的雨")
                   if item["id"] == "s6"][0]["snippet"]
        self.assertIn("中秋的雨", snippet)
        self.assertTrue(snippet.startswith("…") and snippet.endswith("…"))

    def test_snippet_never_comes_from_summary_rows(self):
        """摘要不是原话：拿它对用户说「你当时说过」是失真。"""
        self.store.append("s7", row("user", "开头一句"))
        self.raw_append("s7", {"role": "summary", "upto": 1,
                               "text": "【提到的人与事】只出现在梗概里的词"})
        self.assertEqual(self.store.search("只出现在梗概里的词"), [])


class TestRenameService(_Root):
    """接口层：非法入参一律 INVALID_ARG，不能冒成 500。"""

    def setUp(self):
        super().setUp()
        self.service = AIService(None, None, None, lambda *args: None)
        self.service.conversations = self.store
        self.store.append("s1", row("user", "第一句"))
        self.store.append("s1", row("assistant", "第二句"))

    def test_blank_title_is_invalid_arg(self):
        for bad in ("", "   ", "\n\t"):
            with self.assertRaises(AppError) as ctx:
                self.service.session_rename("s1", bad)
            self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_illegal_session_id_is_invalid_arg(self):
        for bad in ("../etc", "a" * 41, "有空格 的"):
            with self.assertRaises(AppError) as ctx:
                self.service.session_rename(bad, "名字")
            self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_archived_session_cannot_be_renamed(self):
        self.store.archive_session("s1")
        with self.assertRaises(AppError) as ctx:
            self.service.session_rename("s1", "名字")
        self.assertEqual(ctx.exception.code, "INVALID_ARG")
        self.assertFalse(self.store.exists("s1"), "改名不许把归档的会话拉回活动区")

    def test_rename_keeps_messages_and_becomes_manual(self):
        result = self.service.session_rename("s1", "小葵花那件事")
        self.assertEqual(result["entry"]["title"], "小葵花那件事")
        self.assertEqual(result["entry"]["title_kind"], "manual")
        self.assertEqual(result["entry"]["messages"], 2)
        msgs = [r["text"] for r in self.store.read("s1")
                if r.get("role") in ("user", "assistant")]
        self.assertEqual(msgs, ["第一句", "第二句"])

    def test_rename_after_auto_title_wins(self):
        self.store.set_title("s1", "模型起的", auto=True)
        self.assertEqual(self.service.session_rename("s1", "我改的")["entry"]["title_kind"],
                         "manual")
        self.assertEqual(self.store.list()[0]["title"], "我改的")


class TestAutoTitleEdge(_Root):
    """自动起名的阈值临界与写入条件。"""

    def setUp(self):
        super().setUp()
        self.store.create("s1")
        self.calls = []

    def _service(self, text: str = "小葵花那件事"):
        def factory(_creds):
            def chat(messages, tools=None):
                self.calls.append(messages)
                return {"content": text}
            return type("C", (), {"chat": staticmethod(chat)})()
        return AiCompactService(self.store, factory,
                                lambda: {"api_key": "k", "base_url": "u", "model": "m"})

    def _fill(self, count: int) -> None:
        for index in range(count):
            self.store.append("s1", row("user" if index % 2 == 0 else "assistant",
                                        f"第{index}条消息"))

    def test_empty_session_never_asks_model(self):
        with patch.dict(CONFIG, {"ai_auto_title_messages": 0}):
            self.assertEqual(self._service().maybe_title("s1"), "")
        self.assertEqual(self.calls, [], "空标签不该为一个名字去调模型")

    def test_exact_threshold_asks_model(self):
        self._fill(6)
        with patch.dict(CONFIG, FAST):
            self.assertEqual(self._service().maybe_title("s1"), "小葵花那件事")
        self.assertEqual(len(self.calls), 1)

    def test_one_below_threshold_does_not_ask(self):
        self._fill(5)
        with patch.dict(CONFIG, FAST):
            self.assertEqual(self._service().maybe_title("s1"), "")
        self.assertEqual(self.calls, [])

    def test_written_name_replaces_guess_without_touching_messages(self):
        self._fill(6)
        self.assertEqual(self.store.list()[0]["title_kind"], "guess")
        with patch.dict(CONFIG, FAST):
            self._service().maybe_title("s1")
        entry = self.store.list()[0]
        self.assertEqual(entry["title"], "小葵花那件事")
        self.assertEqual(entry["title_kind"], "auto")
        self.assertEqual(entry["messages"], 6)

    def test_model_reply_with_quotes_and_period_is_cleaned(self):
        self._fill(6)
        with patch.dict(CONFIG, FAST):
            self._service("「小葵花那件事」。").maybe_title("s1")
        self.assertEqual(self.store.list()[0]["title"], "小葵花那件事")


if __name__ == "__main__":
    unittest.main()
