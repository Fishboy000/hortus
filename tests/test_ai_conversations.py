"""多对话分页：一个标签一个 JSONL 文件，归档＝落档、删除＝不保留数据。

三层都测：文件层（AiConversationStore 的隔离 / 搬移 / 真删 / 越权 id）、
服务层（AIService 按 session_id 读写、旧流水只读留档、跑任务时挡清理）、
接口层（AiApi 信封 + session_id 转发）。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.api.handlers.ai import AiApi
from app.core.agent import profile_of
from app.data.ai_conversations import TITLE_CHARS, AiConversationStore
from app.data.ai_store import AiChatStore
from app.services.ai_service import AIService

AGENT = "gardener"


def _row(role: str, text: str, session: str = "s1") -> dict:
    return {"ts": "2026-11-12T10:00:00", "session": session,
            "agent_id": AGENT, "role": role, "text": text}


class _NoRunner:
    """chat_start 会把模型调用丢进后台线程，测试里换成空跑，不触发网络。"""


def _service(root: Path) -> tuple[AIService, AiConversationStore, AiChatStore]:
    chat = AiChatStore(root.parent / "ai_chat.jsonl")
    store = AiConversationStore(root)
    service = AIService(None, chat, None, lambda *args: None)
    service.conversations = store
    return service, store, chat


class TestConversationStore(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "conv"
        self.store = AiConversationStore(self.root)

    def tearDown(self):
        self._tmp.cleanup()

    def test_create_makes_visible_empty_tab(self):
        entry = self.store.create("s1")
        self.assertTrue((self.root / "s1.jsonl").exists())
        self.assertEqual(entry["id"], "s1")
        self.assertEqual(entry["title"], "新对话")
        self.assertEqual(entry["messages"], 0)
        self.assertEqual([x["id"] for x in self.store.list()], ["s1"])

    def test_create_is_idempotent(self):
        self.store.create("s1")
        self.store.append("s1", _row("user", "第一句"))
        self.store.create("s1")
        self.assertEqual(len(self.store.list()), 1)
        self.assertEqual(len(self.store.read("s1")), 1)

    def test_title_comes_from_first_user_message(self):
        self.store.append("s1", _row("user", "这一段很长很长很长很长的标题要截掉"))
        self.store.append("s1", _row("assistant", "好的"))
        entry = self.store.list()[0]
        self.assertTrue(entry["title"].endswith("…"))
        self.assertLessEqual(len(entry["title"]), TITLE_CHARS + 1)
        self.assertEqual(entry["messages"], 2)

    def test_rows_are_isolated_per_session(self):
        self.store.append("s1", _row("user", "甲的话", "s1"))
        self.store.append("s2", _row("user", "乙的话", "s2"))
        self.assertEqual([r["text"] for r in self.store.read("s1")], ["甲的话"])
        self.assertEqual([r["text"] for r in self.store.read("s2")], ["乙的话"])

    def test_archive_moves_file_and_restore_brings_it_back(self):
        self.store.append("s1", _row("user", "要归档"))
        self.assertTrue(self.store.archive_session("s1"))
        self.assertEqual(self.store.list(), [])
        self.assertEqual([x["id"] for x in self.store.list(archived=True)], ["s1"])
        self.assertTrue(self.store.restore("s1"))
        self.assertEqual(self.store.list(archived=True), [])
        self.assertEqual([r["text"] for r in self.store.read("s1")], ["要归档"])

    def test_delete_removes_data_for_good(self):
        self.store.append("s1", _row("user", "要删掉"))
        self.assertTrue(self.store.delete("s1"))
        self.assertFalse((self.root / "s1.jsonl").exists())
        self.assertFalse(self.store.delete("s1"))
        self.store.append("s2", _row("user", "归档后删"))
        self.store.archive_session("s2")
        self.assertTrue(self.store.delete("s2", archived=True))
        self.assertFalse((self.root / "archive" / "s2.jsonl").exists())

    def test_archive_never_overwrites_existing_archive(self):
        self.store.append("s1", _row("user", "旧档"))
        self.store.archive_session("s1")
        self.store.append("s1", _row("user", "新档"))
        self.assertFalse(self.store.archive_session("s1"))
        self.assertEqual([r["text"] for r in self.store.read("s1", True)], ["旧档"])

    def test_restore_never_overwrites_active_session(self):
        self.store.append("s1", _row("user", "归档版"))
        self.store.archive_session("s1")
        self.store.append("s1", _row("user", "活动版"))
        self.assertFalse(self.store.restore("s1"))
        self.assertEqual([r["text"] for r in self.store.read("s1")], ["活动版"])

    def test_invalid_ids_cannot_escape_root(self):
        for sid in ("", "../evil", "a/b", "a.jsonl!", "x" * 41, "空间"):
            self.assertFalse(self.store.valid(sid), sid)
            self.assertFalse(self.store.exists(sid))
            self.assertEqual(self.store.read(sid), [])
        with self.assertRaises(ValueError):
            self.store.create("../evil")

    def test_corrupt_lines_are_skipped(self):
        path = self.root / "s1.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"role":"user","text":"好的"}\n坏行\n[]\n', encoding="utf-8")
        self.assertEqual([r["text"] for r in self.store.read("s1")], ["好的"])


class TestPagedSessions(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.service, self.store, self.chat = _service(Path(self._tmp.name) / "conv")

    def tearDown(self):
        self._tmp.cleanup()

    def test_new_session_creates_file_and_returns_entry(self):
        made = self.service.new_session(AGENT)
        self.assertIn("entry", made)
        self.assertEqual(made["entry"]["title"], "新对话")
        self.assertTrue((self.store.root / f"{made['session']}.jsonl").exists())
        self.assertEqual(len(self.service.session_list()["sessions"]), 1)

    def test_history_and_context_are_scoped_to_one_session(self):
        self.store.append("s1", _row("user", "甲的问题", "s1"))
        self.store.append("s1", _row("assistant", "甲的回答", "s1"))
        self.store.append("s2", _row("user", "乙的问题", "s2"))
        rows = self.service.history(0, AGENT, "s1")
        self.assertEqual([r["text"] for r in rows], ["甲的问题", "甲的回答"])
        ctx = self.service._context("s1", AGENT)
        self.assertEqual([r["content"] for r in ctx], ["甲的问题", "甲的回答"])
        self.assertEqual(self.service.history(0, AGENT, "nope"), [])

    def test_start_writes_to_given_session(self):
        with patch.object(AIService, "_run", lambda self, job, profile, scope: None):
            started = self.service.start(agent_id=AGENT, text="继续聊", scope={},
                                         spot={"session_id": "s1"})
        self.assertEqual(started["session"], "s1")
        self.assertTrue((self.store.root / "s1.jsonl").exists())

    def test_start_rejects_archived_session(self):
        self.store.append("s1", _row("user", "旧话"))
        self.store.archive_session("s1")
        with self.assertRaises(Exception) as ctx:
            self.service.start(agent_id=AGENT, text="继续聊", scope={},
                               spot={"session_id": "s1"})
        self.assertIn("归档", str(ctx.exception))

    def test_archive_restore_and_delete_endpoints(self):
        self.store.append("s1", _row("user", "落档"))
        self.assertTrue(self.service.session_archive("s1")["archived"])
        self.assertEqual(len(self.service.session_list()["archived"]), 1)
        self.assertEqual(self.service.history(0, AGENT, "s1")[0]["text"], "落档")
        self.assertTrue(self.service.session_restore("s1")["restored"])
        self.assertTrue(self.service.session_delete("s1")["deleted"])
        self.assertEqual(self.service.session_list()["sessions"], [])

    def test_running_job_blocks_archive_and_delete(self):
        self.store.append("s1", _row("user", "还在跑"))
        self.service._jobs["j1"] = {"status": "running", "session": "s1",
                                    "agent_id": AGENT}
        for action in (self.service.session_archive, self.service.session_delete):
            with self.assertRaises(Exception) as ctx:
                action("s1")
            self.assertIn("等它结束", str(ctx.exception))
        self.service._jobs.clear()

    def test_status_stays_running_until_rows_are_saved(self):
        """归档守卫按 running 判定：流水没落盘之前不能提前放行，否则会写回幽灵文件。"""
        job = {"id": "j1", "status": "running", "session": "s1",
               "agent_id": AGENT, "text": "问题", "steps": [],
               "result": None, "error": None}
        seen = []

        def fake_think(self, current, profile, scope):
            current["result"] = {"text": "答复"}

        def fake_save(self, current):
            seen.append(current["status"])

        self.service._jobs["j1"] = job
        with patch.object(AIService, "_think", fake_think), \
                patch.object(AIService, "_save", fake_save):
            self.service._run(job, profile_of(AGENT), {})
        self.assertEqual(seen, ["running"])
        self.assertEqual(job["status"], "done")

    def test_old_chat_log_is_never_touched(self):
        self.chat.append(_row("user", "旧流水", "sess-old"))
        before = self.chat.recent(None)
        self.service.new_session(AGENT)
        self.service.clear_history(AGENT)
        self.store.append("s1", _row("user", "新标签"))
        self.assertEqual(self.chat.recent(None), before)
        self.assertEqual([r["text"] for r in self.service.history(0, AGENT, "s1")],
                         ["新标签"])

    def test_invalid_id_is_rejected_by_service(self):
        for action in (self.service.session_archive, self.service.session_restore,
                       self.service.session_delete):
            with self.assertRaises(Exception):
                action("../evil")


class TestSessionEndpoints(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.service, self.store, self.chat = _service(Path(self._tmp.name) / "conv")
        self.api = AiApi(self.service, _NoRunner(), _NoRunner())

    def tearDown(self):
        self._tmp.cleanup()

    def test_session_list_envelope(self):
        self.assertEqual(self.api.session_list({})["data"],
                         {"sessions": [], "archived": []})
        self.store.append("s1", _row("user", "一段话"))
        data = self.api.session_list({})["data"]
        self.assertEqual([x["id"] for x in data["sessions"]], ["s1"])

    def test_chat_start_forwards_session_id(self):
        with patch.object(AIService, "_run", lambda self, job, profile, scope: None):
            reply = self.api.chat_start({"agent_id": AGENT, "text": "你好",
                                         "session_id": "s1"})
        self.assertTrue(reply["ok"])
        self.assertEqual(reply["data"]["session"], "s1")
        self.assertEqual(reply["data"]["agent"]["id"], profile_of(AGENT).id)

    def _spot_of(self, params: dict) -> dict:
        """只截 start 的入参：_run 换成空跑，不起线程、不出网络。"""
        seen = {}

        def fake(self, **kwargs):
            seen.update(kwargs)
            return {"job_id": "j", "session": "s1", "agent": {"id": AGENT}}

        with patch.object(AIService, "start", fake):
            reply = self.api.chat_start({"agent_id": AGENT, "text": "你好", **params})
        self.assertTrue(reply["ok"])
        return seen["spot"]

    def test_chat_start_carries_the_open_node_as_a_spot(self):
        """他眼下开着哪一页：只告知位置，不参与检索范围（范围另有 scope）。"""
        self.assertEqual(self._spot_of({"session_id": "s1", "at": 42}),
                         {"at": 42, "session_id": "s1"})

    def test_chat_start_without_at_is_zero_not_an_error(self):
        """老前端不传 at：整行不出现，但请求不能因缺参数被拒。"""
        self.assertEqual(self._spot_of({}), {"at": 0})

    def test_history_endpoint_uses_session_id(self):
        self.store.append("s1", _row("user", "甲"))
        self.store.append("s2", _row("user", "乙"))
        rows = self.api.history({"agent_id": AGENT, "session_id": "s2"})["data"]
        self.assertEqual([r["text"] for r in rows], ["乙"])

    def test_bad_session_id_returns_error_envelope(self):
        reply = self.api.session_archive({"session_id": "../evil"})
        self.assertFalse(reply["ok"])
        self.assertEqual(reply["error"]["code"], "INVALID_ARG")

    def test_archive_delete_restore_through_api(self):
        self.store.append("s1", _row("user", "走接口"))
        self.assertTrue(self.api.session_archive({"session_id": "s1"})["data"]["archived"])
        self.assertTrue(self.api.session_restore({"session_id": "s1"})["data"]["restored"])
        self.assertTrue(self.api.session_delete({"session_id": "s1"})["data"]["deleted"])


if __name__ == "__main__":
    unittest.main()
