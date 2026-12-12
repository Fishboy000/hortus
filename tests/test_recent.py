"""最近访问回写的单测。

真实约束：`persist_nodes` 每次都留一份 .bak 且只保留 backup_keep 份，每开一篇
笔记就写一次盘，会在几十次操作内把有价值的历史快照全部轮转掉。所以写盘必须节流，
但**内存里的 recent_nodes 要始终是最新的**——别的操作落盘时会顺带写下去，不丢状态。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.config import CONFIG
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AppError
from app.services.node_service import NodeService


class TestTouchRecent(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.garden = root / "garden.json"
        self.contents = root / "node_contents.json"
        atomic_write(self.garden, {"nodes": [], "trash": [], "recent_nodes": []})
        atomic_write(self.contents, {})
        self.store = GardenStore(self.garden, self.contents)
        self.store.load()
        self.repo = NodeRepo(self.store)
        self.svc = NodeService(self.repo, ContentRepo(self.store))
        self.a = self.svc.create_node("甲", None, "note")["id"]
        self.b = self.svc.create_node("乙", None, "note")["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def stored(self) -> list:
        """磁盘上的 recent_nodes（重新读文件，确认真的落盘了）。"""
        raw = json.loads(self.garden.read_text(encoding="utf-8"))
        return raw.get("recent_nodes") or []

    def test_first_touch_writes_to_disk(self):
        res = self.svc.touch_recent(self.a)
        self.assertTrue(res["written"])
        self.assertEqual(self.stored(), [self.a])

    def test_newest_goes_first(self):
        self.svc.touch_recent(self.a)
        self.svc._recent_written_at = float("-inf")   # 绕过节流，模拟隔了很久
        self.svc.touch_recent(self.b)
        self.assertEqual(self.stored(), [self.b, self.a])

    def test_touching_top_entry_is_noop(self):
        self.svc.touch_recent(self.a)
        res = self.svc.touch_recent(self.a)
        self.assertFalse(res["changed"])
        self.assertFalse(res["written"])

    def test_throttle_keeps_memory_fresh_but_skips_disk(self):
        self.svc.touch_recent(self.a)
        res = self.svc.touch_recent(self.b)            # 间隔为 0，必然被节流
        self.assertTrue(res["changed"])
        self.assertFalse(res["written"])
        # 内存里已经是最新的
        self.assertEqual(self.store.raw["recent_nodes"][0], self.b)
        # 磁盘上还是上一次的样子
        self.assertEqual(self.stored(), [self.a])

    def test_throttled_change_lands_on_next_persist(self):
        # 节流只是推迟落盘：别的操作写盘时会顺带把内存里的 recent_nodes 带下去
        self.svc.touch_recent(self.a)
        self.svc.touch_recent(self.b)
        self.store.persist_nodes()
        self.assertEqual(self.stored(), [self.b, self.a])

    def test_reorders_existing_entry(self):
        for nid in (self.a, self.b):
            self.svc.touch_recent(nid)
            self.svc._recent_written_at = float("-inf")
        self.svc.touch_recent(self.a)
        self.assertEqual(self.stored(), [self.a, self.b])

    def test_truncates_to_limit(self):
        total = CONFIG["recent_limit"] + 5
        ids = [self.svc.create_node(f"n{i}", None, "note")["id"] for i in range(total)]
        for nid in ids:
            self.svc.touch_recent(nid)
            self.svc._recent_written_at = float("-inf")
        kept = self.stored()
        self.assertEqual(len(kept), CONFIG["recent_limit"])
        self.assertEqual(kept[0], ids[-1])
        self.assertNotIn(ids[0], kept)

    def test_dirty_ids_do_not_crash(self):
        self.store.raw["recent_nodes"] = ["abc", None, self.a]
        res = self.svc.touch_recent(self.b)
        self.assertTrue(res["changed"])
        self.assertEqual(self.store.raw["recent_nodes"], [self.b, self.a])

    def test_unknown_node_raises(self):
        with self.assertRaises(AppError):
            self.svc.touch_recent(99999)


if __name__ == "__main__":
    unittest.main()
