"""app/services/node_service.py::NodeService.get_recent 的边界单测（只新增）。

三条交办边界 + 附带边界，断言值均为实测：
- 无 `recent_at` 时：完全按 `recent_nodes` 的原顺序返回（不按 id、不按名称）
- 超 limit：截断到 limit 条，且取的是排序后的前 limit 条
- id 已删除：静默跳过，不报错、不占位
- 附：有时间戳的部分倒序且整体垫在无时间戳的前面；脏 id / 重复 id 不崩；
  `path` 是面包屑名称列表；两个键都缺失时返回 []

用临时目录建库，不碰真实数据；get_recent 是只读路径，不写盘。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.services.node_service import NodeService


class BaseRecent(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.garden = root / "garden.json"
        self.contents = root / "node_contents.json"
        atomic_write(self.garden, {"nodes": [], "trash": [], "recent_nodes": []})
        atomic_write(self.contents, {})
        self.store = GardenStore(self.garden, self.contents)
        self.store.load()
        self.svc = NodeService(NodeRepo(self.store), ContentRepo(self.store))
        self.folder = self.svc.create_node("工作", None, "folder")["id"]
        self.jia = self.svc.create_node("甲", self.folder, "note")["id"]
        self.yi = self.svc.create_node("乙", None, "note")["id"]
        self.bing = self.svc.create_node("丙", None, "note")["id"]
        self.ding = self.svc.create_node("丁", None, "note")["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def set_recent(self, ids, recent_at=None) -> None:
        self.store.raw["recent_nodes"] = list(ids)
        self.store.raw["recent_at"] = {} if recent_at is None else dict(recent_at)

    def names(self, limit=10) -> list:
        return [item["name"] for item in self.svc.get_recent(limit)]


class TestOrderWithoutRecentAt(BaseRecent):
    def test_raw_order_preserved(self):
        """没有 recent_at → 原样按 recent_nodes 的顺序，不按 id 排。"""
        self.set_recent([self.bing, self.jia, self.ding, self.yi])
        self.assertEqual(self.names(), ["丙", "甲", "丁", "乙"])

    def test_reversed_raw_order_preserved(self):
        self.set_recent([self.yi, self.ding, self.jia, self.bing])
        self.assertEqual(self.names(), ["乙", "丁", "甲", "丙"])

    def test_stamped_part_comes_first_and_desc(self):
        """有时间戳的倒序在前，没时间戳的按原顺序垫后。"""
        self.set_recent([self.yi, self.bing, self.ding],
                        {str(self.yi): "2026-10-01 09:00:00",
                         str(self.ding): "2026-10-28 23:00:00"})
        self.assertEqual(self.names(), ["丁", "乙", "丙"])

    def test_single_stamp_pins_that_one(self):
        self.set_recent([self.yi, self.bing, self.ding],
                        {str(self.bing): "2026-10-05 09:00:00"})
        self.assertEqual(self.names(), ["丙", "乙", "丁"])


class TestLimit(BaseRecent):
    def test_truncates_to_limit(self):
        self.set_recent([self.bing, self.jia, self.ding, self.yi])
        self.assertEqual(self.names(2), ["丙", "甲"])
        self.assertEqual(len(self.svc.get_recent(2)), 2)

    def test_limit_one(self):
        self.set_recent([self.bing, self.jia, self.ding, self.yi])
        self.assertEqual(self.names(1), ["丙"])

    def test_limit_bigger_than_available(self):
        self.set_recent([self.bing, self.jia, self.ding, self.yi])
        self.assertEqual(len(self.svc.get_recent(99)), 4)

    def test_default_limit_is_ten(self):
        self.set_recent([self.bing, self.jia, self.ding, self.yi])
        self.assertEqual(len(self.svc.get_recent()), 4)       # 不足 10 条时全给


class TestDeletedIds(BaseRecent):
    def test_missing_ids_are_skipped(self):
        self.set_recent([self.yi, 9999, self.bing, 8888])
        self.assertEqual(self.names(), ["乙", "丙"])

    def test_all_missing_returns_empty(self):
        self.set_recent([9999, 8888])
        self.assertEqual(self.svc.get_recent(10), [])

    def test_missing_ids_do_not_consume_limit(self):
        """被跳过的 id 不占名额：limit=2 仍应给出两条真实节点。"""
        self.set_recent([9999, self.yi, 8888, self.bing])
        self.assertEqual(self.names(2), ["乙", "丙"])


class TestDirtyInput(BaseRecent):
    def test_dirty_and_duplicate_ids(self):
        self.set_recent(["abc", None, self.yi, self.yi, self.bing, 7.5])
        self.assertEqual(self.names(), ["乙", "丙"])

    def test_path_and_type_fields(self):
        self.set_recent([self.jia, self.yi])
        rows = self.svc.get_recent(10)
        self.assertEqual(rows[0]["path"], ["工作", "甲"])
        self.assertEqual(rows[0]["type"], "note")
        self.assertEqual(rows[1]["path"], ["乙"])
        self.assertEqual([r["id"] for r in rows], [self.jia, self.yi])

    def test_missing_keys_return_empty(self):
        self.set_recent([])
        self.assertEqual(self.svc.get_recent(10), [])
        self.store.raw.pop("recent_nodes", None)
        self.assertEqual(self.svc.get_recent(10), [])
        self.store.raw.pop("recent_at", None)
        self.assertEqual(self.svc.get_recent(10), [])

    def test_get_recent_is_read_only(self):
        """只读路径不该写盘：recent_nodes 原样、不生成 .bak 之外的改动。"""
        self.set_recent([self.bing, self.yi])
        self.svc.get_recent(10)
        self.assertEqual(self.store.raw["recent_nodes"], [self.bing, self.yi])


if __name__ == "__main__":
    unittest.main()
