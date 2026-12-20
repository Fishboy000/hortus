"""外部 agent 写操作流水：追加、最近倒序、压缩保留、坏行跳过。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.data.agent_audit import AgentAudit


class TestAgentAudit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "agent_audit.jsonl"
        self.audit = AgentAudit(self.path, keep=3)

    def tearDown(self):
        self.tmp.cleanup()

    def test_record_and_recent_are_newest_first(self):
        self.audit.record("upsert", id=1, name="一")
        self.audit.record("delete_node", id=2, name="二")
        rows = self.audit.recent(5)
        self.assertEqual([r["action"] for r in rows], ["delete_node", "upsert"])
        self.assertEqual(rows[0]["name"], "二")

    def test_compact_keeps_last_n(self):
        for i in range(6):
            self.audit.record("upsert", id=i)
        self.audit.compact()
        rows = self.audit.recent(10)
        self.assertEqual([r["id"] for r in rows], [5, 4, 3])

    def test_bad_lines_are_skipped(self):
        self.audit.record("upsert", id=1)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write("{坏行\n\n")
        rows = self.audit.recent(10)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], 1)


if __name__ == "__main__":
    unittest.main()