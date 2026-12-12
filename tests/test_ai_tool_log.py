"""AI 工具日志：只记名称 / 成败 / 耗时 / 参数键名，滚动截断。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.core.agent import GARDENER
from app.data.ai_tool_log import AiToolLog
from app.services.ai_service import AIService


class _Repo:
    def all(self):
        return []


class _Spy:
    def __init__(self):
        self.repo = _Repo()

    def run_read_tool(self, *args, **kwargs):
        return {"hits": []}


class TestAiToolLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "ai_tools.jsonl"
        self.log = AiToolLog(self.path)
        self.service = AIService(None, None, _Spy(), None)
        self.service.tool_log = self.log

    def tearDown(self):
        self.tmp.cleanup()

    def _write_round(self, info, job_id="job1"):
        self.service._log_round(
            {"id": job_id, "agent_id": "gardener", "session": "s1"}, info)

    def test_line_keeps_locator_but_no_argument_values(self):
        info = {"tools": [], "has_plan": False}
        self.service._note_tool({"log": info}, {"name": "find_nodes"},
                                {"query": "秘密正文", "parent_id": 1},
                                ({"hits": []}, 0.0))
        self.service._note_tool({"log": info}, {"name": "propose_plan"},
                                {"title": "标题", "ops": [{"kind": "move_node"}]},
                                ({"plan_id": "p"}, 0.0))
        self._write_round(info)
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn("秘密正文", text)
        self.assertNotIn("标题", text)
        row = json.loads(text.strip())
        self.assertEqual((row["job_id"], row["agent_id"], row["session"]),
                         ("job1", "gardener", "s1"))
        self.assertTrue(row["has_plan"])
        self.assertEqual(row["tools"][0]["name"], "find_nodes")
        self.assertTrue(row["tools"][0]["ok"])
        self.assertEqual(row["tools"][0]["keys"], ["parent_id", "query"])
        self.assertIn("ms", row["tools"][0])

    def test_error_result_marks_not_ok(self):
        info = {"tools": [], "has_plan": False}
        self.service._note_tool({"log": info}, {"name": "get_note"}, {"id": 1},
                                ({"error": "不存在"}, 0.0))
        self._write_round(info)
        row = json.loads(self.path.read_text(encoding="utf-8").strip())
        self.assertFalse(row["tools"][0]["ok"])

    def test_failed_propose_does_not_set_has_plan(self):
        info = {"tools": [], "has_plan": False}
        self.service._note_tool({"log": info}, {"name": "propose_plan"}, {"ops": []},
                                ({"error": "空计划"}, 0.0))
        self.assertFalse(info["has_plan"])

    def test_call_tool_records_without_argument_values(self):
        info = {"tools": [], "has_plan": False}
        job = {"id": "job1", "agent_id": "gardener", "session": "s1",
               "steps": [], "read_calls": 0,
               "seen_node_ids": set(), "seen_att_ids": set()}
        ctx = {"job": job, "allowed": set(), "scope": {}, "profile": GARDENER,
               "log": info}
        self.service._call_tool(
            ctx, {"name": "find_nodes", "arguments": '{"query":"秘密正文"}'})
        self._write_round(info)
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn("秘密正文", text)
        self.assertEqual(json.loads(text.strip())["tools"][0]["keys"], ["query"])

    def test_rolls_off_old_lines_beyond_cap(self):
        small = AiToolLog(self.path, max_lines=3)
        for index in range(5):
            small.write({"id": f"j{index}", "agent_id": "a", "session": "s"},
                        [{"name": "t", "ok": True, "ms": index}], False)
        lines = self.path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 3)
        self.assertEqual([json.loads(line)["job_id"] for line in lines],
                         ["j2", "j3", "j4"])


if __name__ == "__main__":
    unittest.main()
