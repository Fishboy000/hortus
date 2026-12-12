"""拖拽插位：`move(index=...)` 的落位与整层重编号。

单独成文件是因为 test_services.py 已经顶在 300 行红线上（map_check 的 [体量] 项），
再往里塞就要破线。setUp 与那边的 BaseCase 同构，但刻意不跨文件 import——
`discover -s tests` 和 `-m unittest tests.xxx` 两种跑法的模块名不一样，跨文件 import
会踩到同一个测试类被加载两次的坑。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.services.node_service import NodeService


class MoveIndexCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.garden = root / "garden.json"
        self.contents = root / "node_contents.json"
        atomic_write(self.garden, {"nodes": [], "trash": []})
        atomic_write(self.contents, {})

        self.store = GardenStore(self.garden, self.contents)
        self.store.load()
        self.node_repo = NodeRepo(self.store)
        self.content_repo = ContentRepo(self.store)
        self.nodes = NodeService(self.node_repo, self.content_repo)

    def tearDown(self):
        self.tmp.cleanup()

    def children_ids(self, parent_id) -> list:
        """按显示顺序（sort_key）取子节点 id，和前端看到的顺序是同一份口径。"""
        return [n.id for n in self.node_repo.children_of(parent_id)]


class TestMoveIndex(MoveIndexCase):
    def test_insert_at_index_reorders_siblings(self):
        root = self.nodes.create_node("根", None, "folder")
        a = self.nodes.create_node("A", root["id"], "note")
        b = self.nodes.create_node("B", root["id"], "note")
        c = self.nodes.create_node("C", root["id"], "note")
        self.assertEqual(self.children_ids(root["id"]), [a["id"], b["id"], c["id"]])

        self.nodes.move_node(c["id"], root["id"], index=0)
        self.assertEqual(self.children_ids(root["id"]), [c["id"], a["id"], b["id"]])
        self.assertEqual([self.node_repo.get(i).order for i in self.children_ids(root["id"])],
                         [0, 1, 2])

    def test_without_index_appends_to_end(self):
        """不传 index 必须保持老行为（追加到末尾），右键「移动到…」还靠它。"""
        root = self.nodes.create_node("根", None, "folder")
        a = self.nodes.create_node("A", root["id"], "note")
        b = self.nodes.create_node("B", root["id"], "note")
        c = self.nodes.create_node("C", root["id"], "note")
        self.nodes.move_node(a["id"], root["id"])
        self.assertEqual(self.children_ids(root["id"]), [b["id"], c["id"], a["id"]])

    def test_cross_parent_insert(self):
        src = self.nodes.create_node("甲", None, "folder")
        dst = self.nodes.create_node("乙", None, "folder")
        a1 = self.nodes.create_node("a1", src["id"], "note")
        a2 = self.nodes.create_node("a2", src["id"], "note")
        b1 = self.nodes.create_node("b1", dst["id"], "note")
        b2 = self.nodes.create_node("b2", dst["id"], "note")

        self.nodes.move_node(a2["id"], dst["id"], index=0)
        self.assertEqual(self.children_ids(dst["id"]), [a2["id"], b1["id"], b2["id"]])
        self.assertEqual(self.children_ids(src["id"]), [a1["id"]])
        self.assertEqual(self.node_repo.get(a2["id"]).parent_id, dst["id"])

    def test_siblings_updated_at_untouched(self):
        """插位只改 order：一排兄弟的「最后修改」不该被这次移动一起改掉。"""
        root = self.nodes.create_node("根", None, "folder")
        a = self.nodes.create_node("A", root["id"], "note")
        b = self.nodes.create_node("B", root["id"], "note")
        c = self.nodes.create_node("C", root["id"], "note")
        stamp = "2000-01-01 00:00:00"
        for nid in (a["id"], b["id"]):
            self.node_repo.get(nid).updated_at = stamp

        self.nodes.move_node(c["id"], root["id"], index=0)
        self.assertEqual(self.node_repo.get(a["id"]).updated_at, stamp)
        self.assertEqual(self.node_repo.get(b["id"]).updated_at, stamp)

    def test_index_survives_reload(self):
        """重编号必须真的落盘：重读 garden.json 后顺序仍在。"""
        root = self.nodes.create_node("根", None, "folder")
        a = self.nodes.create_node("A", root["id"], "note")
        b = self.nodes.create_node("B", root["id"], "note")
        self.nodes.move_node(b["id"], root["id"], index=0)

        fresh = NodeRepo(GardenStore(self.garden, self.contents))
        fresh.store.load()
        self.assertEqual([n.id for n in fresh.children_of(root["id"])], [b["id"], a["id"]])


if __name__ == "__main__":
    unittest.main()
