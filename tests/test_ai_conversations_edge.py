"""多对话分页 · 边界测试。

只打边界，不重复 test_ai_conversations.py 的正常路径：脏文件名、空白标题、
负数 limit、同名双区、扫描/搬移竞态、非法 id 信封、字符串 archived、真实
bridge 分派、规模与并发。发现的问题最小修复，不做口径重定义。
"""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from app.api.bridge import Api
from app.data.ai_conversations import TITLE_CHARS
from app.api.calls.ai import AiCalls
from app.api.handlers.ai import AiApi
from app.config import CONFIG
from app.data.ai_conversations import AiConversationStore
from app.data.ai_store import AiChatStore
from app.errors import AppError
from app.services.ai_service import AIService

AGENT = "gardener"


def row(role: str, text: str, session: str = "s1") -> dict:
    return {"ts": "2026-11-12T10:00:00", "session": session,
            "agent_id": AGENT, "role": role, "text": text}


def make_service(root: Path):
    chat = AiChatStore(root.parent / "ai_chat.jsonl")
    store = AiConversationStore(root)
    service = AIService(None, chat, None, lambda *args: None)
    service.conversations = store
    return service, store, chat


class _NoRunner:
    pass


class StoreEdge(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "conv"
        self.store = AiConversationStore(self.root)

    def test_blank_first_message_falls_back_to_default_title(self):
        self.store.append("s1", row("user", "   \n\t  "))
        self.assertEqual(self.store.list()[0]["title"], "新对话")

    def test_control_chars_and_quotes_roundtrip(self):
        text = '第一行\n第二行\t"引号" \\ 反斜杠 \x00 结尾'
        self.store.append("s1", row("user", text))
        self.assertEqual(self.store.read("s1")[0]["text"], text)
        self.assertNotIn("\n", self.store.list()[0]["title"])

    def test_unicode_emoji_title_is_truncated_safely(self):
        self.store.append("s1", row("user", "😀" * 20 + "中文尾巴"))
        title = self.store.list()[0]["title"]
        self.assertLessEqual(len(title), TITLE_CHARS + 1)
        self.assertTrue(title.endswith("…"))

    def test_non_object_json_lines_are_skipped(self):
        path = self.root / "s1.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('null\n123\n"str"\n[1,2]\n'
                        + json.dumps(row("user", "有效"), ensure_ascii=False)
                        + '\n{broken\n', encoding="utf-8")
        self.assertEqual([r["text"] for r in self.store.read("s1")], ["有效"])

    def test_partial_last_line_without_newline(self):
        path = self.root / "s1.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(row("user", "没换行"), ensure_ascii=False),
                        encoding="utf-8")
        self.assertEqual(len(self.store.read("s1")), 1)

    def test_half_megabyte_line_stays_readable(self):
        self.store.append("s1", row("user", "字" * 500_000))
        rows = self.store.read("s1")
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows[0]["text"]), 500_000)

    def test_illegal_filenames_are_not_exposed_as_tabs(self):
        self.root.mkdir(parents=True, exist_ok=True)
        for name in ("a.b.jsonl", ".jsonl", "空间.jsonl", "ok.jsonl"):
            (self.root / name).write_text(
                json.dumps(row("user", name), ensure_ascii=False) + "\n",
                encoding="utf-8")
        self.assertEqual([e["id"] for e in self.store.list()], ["ok"])

    def test_list_survives_file_disappearing_mid_scan(self):
        self.store.append("s1", row("user", "甲"))
        self.store.append("s2", row("user", "乙"))
        original = Path.stat

        def flaky(self, *args, **kwargs):
            if self.name == "s2.jsonl":
                # 真实的文件消失带 errno；pathlib.exists() 会吞 ENOENT，
                # 但 _entry 里取 mtime 那次仍会冒出来，正好测 list() 的兜底。
                raise FileNotFoundError(2, "No such file or directory")
            return original(self, *args, **kwargs)

        with patch.object(Path, "stat", flaky):
            entries = self.store.list()
        self.assertEqual([e["id"] for e in entries], ["s1"])

    def test_raced_moves_return_false_instead_of_raising(self):
        self.store.append("s1", row("user", "甲"))
        with patch.object(Path, "replace", side_effect=FileNotFoundError("raced")):
            self.assertFalse(self.store.archive_session("s1"))
        self.store.archive.mkdir(parents=True, exist_ok=True)
        (self.store.archive / "s2.jsonl").write_text(
            json.dumps(row("user", "乙"), ensure_ascii=False) + "\n",
            encoding="utf-8")
        with patch.object(Path, "replace", side_effect=FileNotFoundError("raced")):
            self.assertFalse(self.store.restore("s2"))
        with patch.object(Path, "unlink", side_effect=FileNotFoundError("raced")):
            self.assertFalse(self.store.delete("s1"))

    def test_clear_leaves_archive_untouched(self):
        self.store.append("s1", row("user", "活动"))
        self.store.append("s2", row("user", "落档"))
        self.store.archive_session("s2")
        self.assertEqual(self.store.clear(), 1)
        self.assertEqual([e["id"] for e in self.store.list(archived=True)], ["s2"])

    def test_id_boundaries(self):
        for sid in ("a", "-", "_", "A" * 40):
            self.assertTrue(self.store.valid(sid), sid)
        for sid in ("", "A" * 41, "a.b", "../x", "a/b", "空间", "a b"):
            self.assertFalse(self.store.valid(sid), sid)

    def test_root_path_being_a_file_does_not_break_list(self):
        self.root.parent.mkdir(parents=True, exist_ok=True)
        self.root.write_text("not a dir", encoding="utf-8")
        self.assertEqual(self.store.list(), [])
        self.assertEqual(self.store.list(archived=True), [])

    def test_concurrent_appends_keep_every_line_parseable(self):
        errors = []

        def writer(index):
            try:
                for j in range(20):
                    self.store.append("s1", row("user", f"t-{index}-{j}"))
            except Exception as exc:                  # noqa: BLE001 - 收集线程异常
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(errors, [])
        rows = self.store.read("s1")
        self.assertEqual(len(rows), 160)
        self.assertEqual(len({r["text"] for r in rows}), 160)


class ServiceEdge(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.service, self.store, self.chat = make_service(
            Path(self._tmp.name) / "conv")

    def _start(self, **kwargs):
        with patch.object(AIService, "_run",
                          lambda self, job, profile, scope: None):
            spot = {k: kwargs.pop(k) for k in ("session_id", "at") if k in kwargs}
            return self.service.start(agent_id=AGENT,
                                      text=kwargs.pop("text", "问题"),
                                      scope={}, spot=spot)

    def test_negative_limit_keeps_earliest_rows(self):
        for i in range(3):
            self.store.append("s1", row("user", f"第{i}句", "s1"))
        rows = self.service.history(-1, AGENT, "s1")
        self.assertEqual([r["text"] for r in rows], ["第0句", "第1句", "第2句"])

    def test_limit_one_returns_only_last(self):
        self.store.append("s1", row("user", "旧"))
        self.store.append("s1", row("user", "新"))
        self.assertEqual([r["text"] for r in self.service.history(1, AGENT, "s1")],
                         ["新"])

    def test_whitespace_session_id_is_normalized(self):
        started = self._start(session_id="  s1  ")
        self.assertEqual(started["session"], "s1")
        self.assertTrue((self.store.root / "s1.jsonl").exists())

    def test_blank_session_ids_create_distinct_tabs(self):
        first = self._start(session_id="")
        second = self._start(session_id="")
        self.assertNotEqual(first["session"], second["session"])
        self.assertEqual(len(self.store.list()), 2)

    def test_deleted_session_id_starts_empty_not_resurrected(self):
        self.store.append("s1", row("user", "旧话"))
        self.service.session_delete("s1")
        started = self._start(session_id="s1")
        self.assertEqual(started["session"], "s1")
        self.assertEqual(self.service.history(0, AGENT, "s1"), [])

    def test_active_zone_wins_when_same_id_exists_in_both(self):
        self.store.append("s1", row("user", "活动版"))
        self.store.archive.mkdir(parents=True, exist_ok=True)
        (self.store.archive / "s1.jsonl").write_text(
            json.dumps(row("user", "归档版"), ensure_ascii=False) + "\n",
            encoding="utf-8")
        self.assertEqual(
            [r["text"] for r in self.service.history(0, AGENT, "s1")], ["活动版"])

    def test_running_guard_is_session_scoped(self):
        self.store.append("s1", row("user", "在跑"))
        self.store.append("s2", row("user", "空闲"))
        self.service._jobs["j1"] = {"status": "running", "session": "s1",
                                    "agent_id": AGENT}
        self.assertTrue(self.service.session_archive("s2")["archived"])
        with self.assertRaises(AppError):
            self.service.session_archive("s1")

    def test_context_gate_keeps_latest_and_bounds_chars(self):
        latest = "最后一句" + "尾" * 900
        for i in range(40):
            self.store.append("s1", row("user", f"第{i}句" + "字" * 1000, "s1"))
        self.store.append("s1", row("user", latest, "s1"))
        ctx = self.service._context("s1", AGENT)
        self.assertTrue(ctx)
        self.assertEqual(ctx[-1]["content"], latest)
        self.assertLessEqual(sum(len(c["content"]) for c in ctx),
                             CONFIG["ai_history_chars"] + len(latest))

    def test_new_session_ids_do_not_collide(self):
        ids = {self.service.new_session(AGENT)["session"] for _ in range(50)}
        self.assertEqual(len(ids), 50)

    def test_clear_history_never_deletes_conversation_files(self):
        self.store.append("s1", row("user", "留着"))
        self.service.clear_history(AGENT)
        self.assertEqual([e["id"] for e in self.store.list()], ["s1"])


class ApiEdge(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.service, self.store, self.chat = make_service(
            Path(self._tmp.name) / "conv")
        self.api = AiApi(self.service, _NoRunner(), _NoRunner())

    def test_illegal_ids_return_invalid_arg_not_internal(self):
        for sid in ("../evil", "a/b", "", "x" * 41, "空间", "a.b"):
            for name in ("session_archive", "session_restore", "session_delete"):
                reply = getattr(self.api, name)({"session_id": sid})
                self.assertFalse(reply["ok"], f"{name} {sid!r}")
                self.assertEqual(reply["error"]["code"], "INVALID_ARG",
                                 f"{name} {sid!r}")
        # chat_start 走 envelope：非法 id 是错误信封，不是抛异常。
        for sid in ("../evil", "a/b", "x" * 41, "空间", "a.b"):
            reply = self.api.chat_start({"agent_id": AGENT, "text": "你好",
                                         "session_id": sid})
            self.assertFalse(reply["ok"], sid)
            self.assertEqual(reply["error"]["code"], "INVALID_ARG", sid)

    def test_explicit_empty_session_id_follows_default_contract(self):
        """地图 §六 契约：session_id 缺省（含显式空串）由后端自动开新标签。"""
        with patch.object(AIService, "_run",
                          lambda self, job, profile, scope: None):
            reply = self.api.chat_start({"agent_id": AGENT, "text": "你好",
                                         "session_id": ""})
        self.assertTrue(reply["ok"])
        self.assertTrue(reply["data"]["session"])
        self.assertEqual(len(self.store.list()), 1)

    def test_archived_string_false_does_not_delete_from_archive(self):
        self.store.append("s1", row("user", "落档"))
        self.store.archive_session("s1")
        reply = self.api.session_delete({"session_id": "s1", "archived": "false"})
        self.assertTrue(reply["ok"])
        self.assertFalse(reply["data"]["deleted"])
        self.assertTrue(self.store.exists("s1", archived=True))

    def test_archived_true_deletes_only_archive(self):
        self.store.append("s1", row("user", "活动"))
        self.store.append("s2", row("user", "落档"))
        self.store.archive_session("s2")
        reply = self.api.session_delete({"session_id": "s2", "archived": True})
        self.assertTrue(reply["data"]["deleted"])
        self.assertTrue((self.store.root / "s1.jsonl").exists())

    def test_missing_session_returns_false_envelope(self):
        self.assertTrue(self.api.session_archive({"session_id": "ghost"})["ok"])
        self.assertFalse(self.api.session_archive({"session_id": "ghost"})["data"]["archived"])

    def test_text_length_and_blank_boundaries(self):
        with patch.object(AIService, "_run",
                          lambda self, job, profile, scope: None):
            ok = self.api.chat_start({"agent_id": AGENT, "text": "字" * 4000})
        self.assertTrue(ok["ok"])
        for text in ("字" * 4001, "   \n  "):
            reply = self.api.chat_start({"agent_id": AGENT, "text": text})
            self.assertFalse(reply["ok"])
            self.assertEqual(reply["error"]["code"], "INVALID_ARG")

    def test_history_endpoint_negative_limit(self):
        for i in range(3):
            self.store.append("s1", row("user", f"第{i}句", "s1"))
        rows = self.api.history({"session_id": "s1", "limit": -1})["data"]
        self.assertEqual(len(rows), 3)

    def test_bridge_invoke_dispatches_new_endpoints(self):
        bridge = object.__new__(Api)
        bridge._ai = self.api
        for name in ("ai_session_list", "ai_session_new"):
            self.assertTrue(bridge.invoke(name, {})["ok"], name)
        self.store.create("s1")
        # 带合法 id 才能走完 归档 → 恢复 → 删除 一整轮
        for name in ("ai_session_archive", "ai_session_restore",
                     "ai_session_delete"):
            reply = bridge.invoke(name, {"session_id": "s1"})
            self.assertTrue(reply["ok"], name)
            self.assertTrue(reply["data"].get(
                {"ai_session_archive": "archived",
                 "ai_session_restore": "restored",
                 "ai_session_delete": "deleted"}[name]), name)
        self.assertTrue(all(hasattr(AiCalls, name) for name in
                            ("ai_session_list", "ai_session_archive",
                             "ai_session_restore", "ai_session_delete")))

    def test_bridge_rejects_non_identifier_method_names(self):
        bridge = object.__new__(Api)
        bridge._ai = self.api
        for name in ("ai_session_list; os.system('x')", "_ai", "no_such",
                     "ai_session_list ", "__dict__"):
            self.assertFalse(bridge.invoke(name, {})["ok"], name)


class ScaleEdge(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "conv"
        self.store = AiConversationStore(self.root)

    def test_many_tabs_list_is_complete_and_bounded(self):
        for i in range(120):
            self.store.append(f"s{i:03d}", row("user", f"第{i}段", f"s{i:03d}"))
        started = time.perf_counter()
        entries = self.store.list()
        elapsed = time.perf_counter() - started
        self.assertEqual(len(entries), 120)
        self.assertEqual(len({e["id"] for e in entries}), 120)
        self.assertLess(elapsed, 5.0)

    def test_archive_restore_cycle_preserves_rows(self):
        self.store.append("s1", row("user", "一直都在"))
        for _ in range(50):
            self.assertTrue(self.store.archive_session("s1"))
            self.assertTrue(self.store.restore("s1"))
        self.assertEqual([r["text"] for r in self.store.read("s1")], ["一直都在"])


if __name__ == "__main__":
    unittest.main()
