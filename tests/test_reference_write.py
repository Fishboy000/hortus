"""节点引用写操作：add_reference / remove_reference（referenced_node_ids）。

语义对齐 v1 的 add_node_reference / remove_node_reference：
source=被引用的源节点，target=引用方（把 source 挂进 target 的 referenced_node_ids）。
从 test_reference.py 拆出——那个文件顶到 300 红线，写操作单独成文件。
全部用临时目录建库，不碰真实数据。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core.models import Node
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AppError
from app.services.node_service import NodeService
from app.services.reference_service import ReferenceService


class BaseRefWrite(unittest.TestCase):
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
        self.ref = ReferenceService(self.node_repo, self.content_repo)

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, nid: int, name: str, body: str = "", refs: list | None = None) -> Node:
        node = Node(id=nid, name=name, type="note", referenced_node_ids=refs or [])
        self.node_repo.add(node)
        if body:
            self.content_repo.save(nid, body)
        return node


class TestReferenceWrite(BaseRefWrite):
    def test_add_reference_lands_in_referenced_ids(self):
        self.add(1, "源")
        self.add(2, "引用方")
        res = self.ref.add_reference(1, 2)
        self.assertTrue(res["changed"])
        self.assertEqual(res["source_name"], "源")
        self.assertEqual(res["target_name"], "引用方")
        # 反链 / 出链都要能读到这条新引用
        self.assertIn(1, self.node_repo.get(2).referenced_node_ids)
        back = self.ref.backlinks(1)
        self.assertEqual([it["id"] for it in back["items"]], [2])

    def test_add_reference_is_idempotent(self):
        self.add(1, "源")
        self.add(2, "引用方", refs=[1])
        res = self.ref.add_reference(1, 2)
        self.assertFalse(res["changed"])
        self.assertEqual(self.node_repo.get(2).referenced_node_ids, [1])

    def test_add_reference_rejects_self(self):
        self.add(1, "自己")
        with self.assertRaises(AppError):
            self.ref.add_reference(1, 1)

    def test_add_reference_rejects_missing_node(self):
        self.add(1, "源")
        with self.assertRaises(AppError):
            self.ref.add_reference(1, 999)

    def test_remove_reference_drops_id(self):
        self.add(1, "源")
        self.add(2, "引用方", refs=[1])
        res = self.ref.remove_reference(1, 2)
        self.assertTrue(res["changed"])
        self.assertEqual(self.node_repo.get(2).referenced_node_ids, [])
        self.assertEqual(self.ref.backlinks(1)["items"], [])

    def test_remove_reference_is_idempotent(self):
        self.add(1, "源")
        self.add(2, "引用方")
        res = self.ref.remove_reference(1, 2)
        self.assertFalse(res["changed"])

    def test_remove_reference_rejects_missing_target(self):
        with self.assertRaises(AppError):
            self.ref.remove_reference(1, 999)


class TestDeletePrunesRefs(BaseRefWrite):
    """删除节点时，其它节点 referenced_node_ids 里对它的引用要清理，避免悬空。"""

    def test_delete_node_prunes_dangling_references(self):
        nodes = NodeService(self.node_repo, self.content_repo)
        a = nodes.create_node("甲", None, "note")
        b = nodes.create_node("乙", None, "note")
        a_node = self.node_repo.get(a["id"])
        a_node.referenced_node_ids = [b["id"]]
        self.node_repo.store.persist_nodes()

        nodes.delete_node(b["id"])

        remaining = self.node_repo.get(a["id"])
        self.assertEqual(remaining.referenced_node_ids, [])


if __name__ == "__main__":
    unittest.main()
