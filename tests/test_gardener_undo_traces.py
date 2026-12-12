"""撤销「新建」前的痕迹预检：标签 / 星标 / 其它节点的引用。

同批自己加的标签与引用必须被排除，否则「create_node + add_tag 整批撤销」
会误报冲突。星标没有同批来源，一律算用户改动。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core import gardener_plan as gp
from app.core.gardener_content_ops import GardenerContentOps
from app.core.gardener_plan_content import KIND_CREATE, shape
from app.core.gardener_snapshot import GardenerSnapshot
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.services.node_service import NodeService


class _Attachments:
    def index_by_id(self) -> dict:
        return {}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        garden = root / "garden.json"
        contents = root / "node_contents.json"
        atomic_write(garden, {"nodes": [], "trash": []})
        atomic_write(contents, {})
        self.store = GardenStore(garden, contents)
        self.store.load()
        self.node_repo = NodeRepo(self.store)
        self.content_repo = ContentRepo(self.store)
        self.nodes = NodeService(self.node_repo, self.content_repo)
        self.ops = GardenerContentOps(self.nodes, None, None)
        self.snap = GardenerSnapshot(self.nodes, _Attachments())

    def tearDown(self):
        self.tmp.cleanup()

    def make_create(self, text=None) -> dict:
        item = {"kind": KIND_CREATE, "name": "随笔", "parent_id": None, "type": "note"}
        if text is not None:
            item["text"] = text
        op, problem = shape(KIND_CREATE, item)
        self.assertIsNone(problem)
        op.update({"kind": KIND_CREATE, "id": "op1"})
        return op

    def created(self) -> dict:
        op = self.make_create("原始正文")
        self.ops.create(op)
        return op

    def undo(self, ops: list) -> tuple[list, list]:
        return gp.decide_undo(ops, self.snap.build(ops))

    def add_ref(self, source_id: int, target_id: int) -> None:
        target = self.node_repo.get(target_id)
        target.referenced_node_ids = [source_id]
        self.store.persist_nodes()


class TestTracesBlockUndo(Base):
    def test_tag_blocks_and_names_it(self):
        op = self.created()
        self.nodes.update_node(op["undo"]["node_id"], {"tags": ["用户标签"]})
        conflicts, actions = self.undo([op])
        self.assertEqual(actions, [])
        self.assertIn("标签「用户标签」", conflicts[0]["message"])
        self.assertIn("随笔", conflicts[0]["message"])
        self.assertIn("删掉", conflicts[0]["message"])

    def test_star_blocks(self):
        op = self.created()
        self.nodes.update_node(op["undo"]["node_id"], {"is_starred": True})
        conflicts, actions = self.undo([op])
        self.assertEqual(actions, [])
        self.assertIn("星标", conflicts[0]["message"])

    def test_foreign_ref_blocks(self):
        op = self.created()
        source = self.nodes.create_node("引用者", None, "note")
        self.add_ref(source["id"], op["undo"]["node_id"])
        conflicts, actions = self.undo([op])
        self.assertEqual(actions, [])
        self.assertIn("引用", conflicts[0]["message"])

    def test_untouched_create_still_undoes(self):
        op = self.created()
        conflicts, actions = self.undo([op])
        self.assertEqual(conflicts, [])
        self.assertEqual(actions[0]["node_id"], op["undo"]["node_id"])


class TestSameBatchTracesIgnored(Base):
    def test_same_batch_tag_does_not_block(self):
        op = self.created()
        nid = op["undo"]["node_id"]
        tag_op = {"kind": gp.KIND_ADD_TAG, "id": "op2", "node_id": nid, "tag": "同批标签"}
        self.nodes.update_node(nid, {"tags": ["同批标签"]})
        conflicts, actions = self.undo([op, tag_op])
        self.assertEqual(conflicts, [])
        kinds = {action["kind"] for action in actions}
        self.assertIn(gp.KIND_CREATE, kinds)
        self.assertIn(gp.KIND_REMOVE_TAG, kinds)

    def test_user_tag_still_blocks_alongside_batch_tag(self):
        op = self.created()
        nid = op["undo"]["node_id"]
        tag_op = {"kind": gp.KIND_ADD_TAG, "id": "op2", "node_id": nid, "tag": "同批标签"}
        self.nodes.update_node(nid, {"tags": ["同批标签", "用户标签"]})
        conflicts, _ = self.undo([op, tag_op])
        self.assertIn("用户标签", conflicts[0]["message"])
        self.assertNotIn("同批标签", conflicts[0]["message"])

    def test_same_batch_node_ref_does_not_block(self):
        op = self.created()
        nid = op["undo"]["node_id"]
        source = self.nodes.create_node("引用者", None, "note")
        ref_op = {"kind": gp.KIND_ADD_NODE_REF, "id": "op2",
                  "source_id": source["id"], "target_id": nid}
        self.add_ref(source["id"], nid)
        conflicts, actions = self.undo([op, ref_op])
        self.assertEqual(conflicts, [])
        self.assertIn(gp.KIND_CREATE, {action["kind"] for action in actions})


if __name__ == "__main__":
    unittest.main()
