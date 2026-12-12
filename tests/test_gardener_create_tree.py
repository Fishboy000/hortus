"""同一次计划里建父子：create_node 的 parent_id 可填同批更早一条新建的名字。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core import gardener_plan as gp
from app.core.gardener_content_ops import GardenerContentOps
from app.core.gardener_plan_batch import expand_batches
from app.core.gardener_plan_content import MISSING_PARENT
from app.core.gardener_snapshot import GardenerSnapshot
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AppError
from app.services.gardener_runner import GardenerRunner
from app.services.node_service import NodeService

LIMIT = {"content": 60, "structure": 200}


def create(name, parent=None, node_type="note"):
    item = {"kind": "create_node", "name": name, "type": node_type, "reason": "测试"}
    if parent is not None:
        item["parent_id"] = parent
    return item


def move(node_id, parent):
    return {"kind": "move_node", "node_id": node_id, "to_parent_id": parent,
            "reason": "测试"}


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


class TestShapeLink(unittest.TestCase):
    """展开 + 形状：只认本条之前的新建，同名取最近一条，解析失败进 rejects。"""

    def build(self, raw, names=None):
        return gp.sanitize_ops(expand_batches(raw, names), LIMIT)

    def test_eight_nodes_one_plan_all_kept(self):
        raw = [create("内在", node_type="folder"),
               create("身份", "内在"), create("三观", "内在"), create("倾向", "内在"),
               create("性格", "倾向"), create("情绪触发", "倾向"),
               create("思维偏向", "倾向"), create("行为习惯", "倾向")]
        usable, rejects = self.build(raw)
        self.assertEqual((len(usable), len(rejects)), (8, 0))
        by_name = {op["name"]: op for op in usable}
        self.assertEqual(by_name["身份"]["parent_ref_name"], "内在")
        self.assertEqual(by_name["身份"]["parent_ref"], by_name["内在"]["aref"])
        self.assertEqual(by_name["行为习惯"]["parent_ref"], by_name["倾向"]["aref"])

    def test_unknown_parent_name_rejected(self):
        usable, rejects = self.build([create("子", "不在本批")])
        self.assertEqual(usable, [])
        self.assertEqual(rejects[0]["reason"], MISSING_PARENT)
        self.assertEqual(rejects[0]["index"], 1)

    def test_child_before_parent_rejected(self):
        usable, rejects = self.build([create("子", "父"), create("父", node_type="folder")])
        self.assertEqual([op["name"] for op in usable], ["父"])
        self.assertEqual(rejects[0]["reason"], MISSING_PARENT)

    def test_duplicate_names_take_nearest_earlier(self):
        usable, rejects = self.build([create("同名", 100, "folder"),
                                      create("同名", 101, "folder"),
                                      create("子", "同名")])
        self.assertEqual((len(usable), len(rejects)), (3, 0))
        self.assertEqual(usable[2]["parent_ref"], usable[1]["aref"])

    def test_real_id_still_accepted(self):
        usable, rejects = self.build([create("子", "100")])
        self.assertEqual((len(usable), len(rejects)), (1, 0))
        self.assertEqual(usable[0]["parent_id"], 100)
        self.assertNotIn("parent_ref", usable[0])

    def test_same_parent_ref_same_name_dedupes(self):
        usable, rejects = self.build([create("父", node_type="folder"),
                                      create("子", "父"), create("子", "父")])
        self.assertEqual((len(usable), len(rejects)), (2, 1))
        self.assertIn("同父同名同类型", rejects[0]["reason"])

    def test_move_to_created_parent_links_token(self):
        usable, rejects = self.build([create("新夹", node_type="folder"), move(7, "新夹")])
        self.assertEqual((len(usable), len(rejects)), (2, 0))
        self.assertEqual(usable[1]["to_parent_ref"], usable[0]["aref"])
        self.assertEqual(usable[1]["to_parent_ref_name"], "新夹")
        self.assertIsNone(usable[1]["to_parent_id"])

    def test_move_to_unique_existing_name_resolves_id(self):
        usable, rejects = self.build([move(7, "已有夹")], {12: "已有夹"})
        self.assertEqual((len(usable), len(rejects)), (1, 0))
        self.assertEqual(usable[0]["to_parent_id"], 12)
        self.assertNotIn("to_parent_ref", usable[0])

    def test_move_to_ambiguous_name_rejected(self):
        usable, rejects = self.build([move(7, "同名")], {12: "同名", 13: "同名"})
        self.assertEqual(usable, [])
        self.assertIn("2 个同名节点", rejects[0]["reason"])
        self.assertEqual(rejects[0]["index"], 1)

    def test_move_to_missing_name_rejected(self):
        usable, rejects = self.build([move(7, "查无此名")], {})
        self.assertEqual(usable, [])
        self.assertIn("没有叫「查无此名」的节点", rejects[0]["reason"])

    def test_move_numeric_string_still_works(self):
        usable, rejects = self.build([move(7, "12")], {12: "别的节点"})
        self.assertEqual((len(usable), len(rejects)), (1, 0))
        self.assertEqual(usable[0]["to_parent_id"], 12)


class TestExecuteTree(unittest.TestCase):
    """执行：严格按计划顺序先建父后建子；父子同批也能整批撤销。"""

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

    def run_ops(self, raw):
        usable, _ = gp.sanitize_ops(expand_batches(raw), LIMIT)
        for op in usable:
            self.ops.create(op)
            self.ops.link_children(op, usable)
        return usable

    def node_of(self, name):
        return [n for n in self.node_repo.all() if n.name == name][0]

    def test_multilevel_tree_lands_in_order(self):
        self.run_ops([create("内在", node_type="folder"),
                      create("倾向", "内在", "folder"),
                      create("性格", "倾向"), create("行为习惯", "倾向")])
        inner = self.node_of("内在").id
        lean = self.node_of("倾向").id
        self.assertIsNone(self.node_of("内在").parent_id)
        self.assertEqual(self.node_of("倾向").parent_id, inner)
        self.assertEqual(self.node_of("性格").parent_id, lean)
        self.assertEqual(self.node_of("行为习惯").parent_id, lean)

    def test_parent_not_executed_never_falls_back_to_root(self):
        usable, _ = gp.sanitize_ops(expand_batches(
            [create("内在", node_type="folder"), create("身份", "内在")]), LIMIT)
        with self.assertRaises(AppError):
            self.ops.create(usable[1])
        self.assertEqual(self.node_repo.all(), [])

    def test_move_into_new_node_lands(self):
        target = self.nodes.create_node("要移的", None, "note")
        usable, _ = gp.sanitize_ops(expand_batches(
            [create("新夹", node_type="folder"), move(target["id"], "新夹")]), LIMIT)
        runner = GardenerRunner(_Deps(self.nodes), _Plans())
        plan = {"id": "gp1", "status": "pending", "ops": usable, "rejects": []}
        runner.plans.add(plan)
        result = runner.execute("gp1", [])
        self.assertEqual(result["executed"], 2)
        self.assertEqual(self.node_of("要移的").parent_id, self.node_of("新夹").id)
        self.assertEqual(usable[1]["to_parent_id"], self.node_of("新夹").id)

    def test_move_refuses_when_parent_create_not_selected(self):
        target = self.nodes.create_node("要移的", None, "note")
        usable, _ = gp.sanitize_ops(expand_batches(
            [create("新夹", node_type="folder"), move(target["id"], "新夹")]), LIMIT)
        runner = GardenerRunner(_Deps(self.nodes), _Plans())
        plan = {"id": "gp1", "status": "pending", "ops": usable, "rejects": []}
        runner.plans.add(plan)
        result = runner.execute("gp1", [usable[1]["id"]])
        self.assertEqual(result["executed"], 0)
        self.assertEqual(usable[1]["status"], "failed")
        self.assertIn("没有先建好", usable[1]["error"])
        self.assertIsNone(self.node_of("要移的").parent_id)

    def test_undo_create_and_move_into_it_as_one_batch(self):
        target = self.nodes.create_node("要移的", None, "note")
        usable, _ = gp.sanitize_ops(expand_batches(
            [create("新夹", node_type="folder"), move(target["id"], "新夹")]), LIMIT)
        runner = GardenerRunner(_Deps(self.nodes), _Plans())
        plan = {"id": "gp1", "status": "pending", "ops": usable, "rejects": []}
        runner.plans.add(plan)
        runner.execute("gp1", [])
        result = runner.undo("gp1")
        self.assertFalse(result["aborted"])
        self.assertEqual(result["undone"], 2)
        self.assertIsNone(self.node_of("要移的").parent_id)
        self.assertEqual([n.name for n in self.node_repo.all()], ["要移的"])

    def test_undo_nested_tree(self):
        ops = self.run_ops([create("内在", node_type="folder"), create("身份", "内在")])
        conflicts, actions = gp.decide_undo(ops, self.snap.build(ops))
        self.assertEqual(conflicts, [])
        self.assertEqual([a["kind"] for a in actions], ["create_node", "create_node"])
        for action in actions:
            self.ops.undo_create(action)
        self.assertEqual(self.node_repo.all(), [])


if __name__ == "__main__":
    unittest.main()
