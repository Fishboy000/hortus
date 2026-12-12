"""撤销的三条防误判：移动的同级顺序、标签空转、计划状态与 op 状态对齐。

同级顺序在执行前记快照，撤销前比对现场；同批自己造成的兄弟增减不算用户重排。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core import gardener_plan as gp
from app.core.gardener_snapshot import GardenerSnapshot
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AI_BAD_PLAN, AppError
from app.services.gardener_runner import GardenerRunner
from app.services.node_service import NodeService


class _Attachments:
    def index_by_id(self) -> dict:
        return {}


class _Deps:
    def __init__(self, nodes):
        self.node_service = nodes
        self.attachments = _Attachments()
        self.att_ops = self.reference = self.att_refs = self.trash = None


class _Plans:
    def __init__(self):
        self.plans = {}

    def add(self, plan: dict) -> None:
        self.plans[plan["id"]] = plan

    def get(self, plan_id: str) -> dict | None:
        return self.plans.get(plan_id)

    def update(self, plan: dict) -> None:
        self.plans[plan["id"]] = plan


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
        self.nodes = NodeService(self.node_repo, ContentRepo(self.store))
        self.snap = GardenerSnapshot(self.nodes, _Attachments())

    def tearDown(self):
        self.tmp.cleanup()

    def make_tree(self) -> dict:
        p = self.nodes.create_node("甲", None, "folder")
        q = self.nodes.create_node("乙", None, "folder")
        kids = {name: self.nodes.create_node(name, p["id"], "note")
                for name in ("A", "N", "B", "S")}
        for name, node in kids.items():
            self.node_repo.update(node["id"], {"order": "ANBS".index(name)})
        self.store.persist_nodes()
        return {"p": p["id"], "q": q["id"], **{k: v["id"] for k, v in kids.items()}}

    def move_op(self, node_id: int, to_parent: int, parent_id: int, op_id: str) -> dict:
        order = self.node_repo.get(node_id).order
        op = {"kind": gp.KIND_MOVE_NODE, "id": op_id, "node_id": node_id,
              "to_parent_id": to_parent, "undo": {"parent_id": parent_id, "order": order}}
        self.snap.move_marks(op)
        self.node_repo.move(node_id, to_parent)
        return op

    def undo(self, ops: list) -> tuple[list, list]:
        return gp.decide_undo(ops, self.snap.build(ops))

    def apply(self, action: dict) -> None:
        self.node_repo.move(action["node_id"], action.get("to_parent_id"),
                            index=action.get("index"))

    def kids(self, parent_id: int) -> list:
        return [node.id for node in self.node_repo.children_of(parent_id)]


class TestMoveSiblingOrder(Base):
    def test_reorder_blocks_undo(self):
        t = self.make_tree()
        op = self.move_op(t["N"], t["q"], t["p"], "op1")
        self.node_repo.move(t["A"], t["p"], index=1)
        conflicts, actions = self.undo([op])
        self.assertEqual(actions, [])
        self.assertIn("同级顺序已被改动", conflicts[0]["message"])

    def test_untouched_restores_position(self):
        t = self.make_tree()
        op = self.move_op(t["N"], t["q"], t["p"], "op1")
        conflicts, actions = self.undo([op])
        self.assertEqual(conflicts, [])
        self.apply(actions[0])
        self.assertEqual(self.kids(t["p"]), [t["A"], t["N"], t["B"], t["S"]])

    def test_same_batch_moves_do_not_block(self):
        t = self.make_tree()
        first = self.move_op(t["N"], t["q"], t["p"], "op1")
        second = self.move_op(t["S"], t["q"], t["p"], "op2")
        conflicts, actions = self.undo([first, second])
        self.assertEqual(conflicts, [])
        for action in actions:
            self.apply(action)
        self.assertEqual(self.kids(t["p"]), [t["A"], t["N"], t["B"], t["S"]])


class TestTagUndoPresent(Base):
    def setUp(self):
        super().setUp()
        self.runner = GardenerRunner(_Deps(self.nodes), _Plans())
        self.nid = self.nodes.create_node("甲", None, "note")["id"]

    def run_plan(self, ops: list) -> dict:
        plan = {"id": "gp1", "status": "pending", "ops": ops, "rejects": []}
        self.runner.plans.add(plan)
        self.runner.execute("gp1", [])
        return plan

    def tags(self) -> list:
        return self.nodes.get_detail(self.nid)["node"].get("tags") or []

    def test_add_existing_tag_then_undo_keeps_it(self):
        self.nodes.update_node(self.nid, {"tags": ["已有"]})
        op = {"kind": gp.KIND_ADD_TAG, "id": "op1", "node_id": self.nid,
              "tag": "已有", "undo": {}}
        self.run_plan([op])
        self.assertIs(op["undo"]["present"], True)
        result = self.runner.undo("gp1")
        self.assertEqual(result["undone"], 0)
        self.assertIn("已有", self.tags())

    def test_remove_absent_tag_then_undo_keeps_absent(self):
        op = {"kind": gp.KIND_REMOVE_TAG, "id": "op1", "node_id": self.nid,
              "tag": "没有", "undo": {}}
        self.run_plan([op])
        self.assertIs(op["undo"]["present"], False)
        result = self.runner.undo("gp1")
        self.assertEqual(result["undone"], 0)
        self.assertNotIn("没有", self.tags())

    def test_normal_add_and_remove_still_work(self):
        add = {"kind": gp.KIND_ADD_TAG, "id": "op1", "node_id": self.nid,
               "tag": "新", "undo": {}}
        self.run_plan([add])
        self.assertIn("新", self.tags())
        self.runner.undo("gp1")
        self.assertNotIn("新", self.tags())

        self.nodes.update_node(self.nid, {"tags": ["旧"]})
        remove = {"kind": gp.KIND_REMOVE_TAG, "id": "op1", "node_id": self.nid,
                  "tag": "旧", "undo": {}}
        self.run_plan([remove])
        self.assertNotIn("旧", self.tags())
        self.runner.undo("gp1")
        self.assertIn("旧", self.tags())


class TestUndoStatus(Base):
    def setUp(self):
        super().setUp()
        self.runner = GardenerRunner(_Deps(self.nodes), _Plans())
        self.nid = self.nodes.create_node("甲", None, "note")["id"]

    def run_plan(self, ops: list) -> dict:
        plan = {"id": "gp1", "status": "pending", "ops": ops, "rejects": []}
        self.runner.plans.add(plan)
        self.runner.execute("gp1", [])
        return plan

    def test_manually_deleted_node_is_skipped_and_plan_consistent(self):
        op = {"kind": gp.KIND_ADD_TAG, "id": "op1", "node_id": self.nid,
              "tag": "标签", "undo": {}}
        plan = self.run_plan([op])
        self.nodes.delete_node(self.nid)
        result = self.runner.undo("gp1")
        self.assertEqual(result["undone"], 0)
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(plan["status"], "undone")
        self.assertEqual(plan["undo_skipped"], ["op1"])
        self.assertEqual([item["status"] for item in plan["ops"]], ["skipped"])

    def test_revert_failure_keeps_plan_partially_undone(self):
        op = {"kind": gp.KIND_ADD_TAG, "id": "op1", "node_id": self.nid,
              "tag": "标签", "undo": {}}
        plan = self.run_plan([op])

        def boom(action, base=None):
            raise AppError(AI_BAD_PLAN, "撤销失败")

        self.runner._revert = boom
        result = self.runner.undo("gp1")
        self.assertEqual(result["errors"][0]["op_id"], "op1")
        self.assertEqual(plan["status"], "partially_undone")
        self.assertEqual([item["status"] for item in plan["ops"]], ["executed"])


if __name__ == "__main__":
    unittest.main()
