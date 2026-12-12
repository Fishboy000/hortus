"""附件三类操作的计划层测试：形状、现场补全、撤销决策。

只覆盖现有实现，不改逻辑；`add_att_refs` 的服务层细项在 test_attachment_flow。
"""

from __future__ import annotations

import unittest

from app.core import gardener_plan as gp
from app.core.gardener_content_plan import GardenerContentPlan
from app.core.gardener_ref_ops import GardenerRefOps
from app.core.models import Node
from app.services.gardener_service import GardenerService


class _Contents:
    def all_texts(self):
        return {}


class _Repo:
    def __init__(self, nodes):
        self._nodes = nodes

    def all(self):
        return self._nodes


class _NodeService:
    def __init__(self, nodes):
        self.nodes = _Repo(nodes)
        self.contents = _Contents()

    def get_detail(self, node_id):
        return {"content": ""}


class _Attachments:
    def __init__(self, entries):
        self._entries = entries

    def index_by_id(self):
        return dict(self._entries)


class _Plans:
    def __init__(self):
        self.added = []

    def add(self, plan):
        self.added.append(plan)


def make_service(nodes, entries):
    service = GardenerService.__new__(GardenerService)
    service.repo = _Repo(nodes)
    service.node_service = _NodeService(nodes)
    service.attachments = _Attachments(entries)
    service.ref_ops = GardenerRefOps(service.attachments)
    service.content_plan = GardenerContentPlan(service.node_service, service.attachments)
    service.plans = _Plans()
    return service


def nodes_with_attachments():
    return [
        Node(id=1, name="源", type="note", attachment_ids=["att_a", "att_b"]),
        Node(id=2, name="目标", type="note"),
    ]


def entries():
    return {
        "att_a": {"id": "att_a", "name": "a.jpg", "node_id": 1, "relative_path": "源/a.jpg"},
        "att_b": {"id": "att_b", "name": "b.txt", "node_id": 1, "relative_path": "源/b.txt"},
    }


class TestAttachmentShape(unittest.TestCase):
    def test_move_attachment_shape(self):
        usable, rejects = gp.sanitize_ops([
            {"kind": "move_attachment", "attachment_id": "att_a", "to_node_id": 2}], 60)
        self.assertEqual(rejects, [])
        self.assertEqual(usable[0]["attachment_id"], "att_a")
        self.assertEqual(usable[0]["to_node_id"], 2)

    def test_rename_attachment_shape(self):
        usable, rejects = gp.sanitize_ops([
            {"kind": "rename_attachment", "attachment_id": "att_a", "name": "新名.jpg"}], 60)
        self.assertEqual(rejects, [])
        self.assertEqual(usable[0]["attachment_id"], "att_a")
        self.assertEqual(usable[0]["name"], "新名.jpg")

    def test_add_att_refs_shape(self):
        usable, rejects = gp.sanitize_ops([
            {"kind": "add_att_refs", "source_id": 1, "target_id": 2}], 60)
        self.assertEqual(rejects, [])
        self.assertEqual(usable[0]["source_id"], 1)
        self.assertEqual(usable[0]["target_id"], 2)


class TestAttachmentEnrich(unittest.TestCase):
    def test_move_attachment_enrich(self):
        service = make_service(nodes_with_attachments(), entries())
        out = service.build_plan("gardener", [
            {"kind": "move_attachment", "attachment_id": "att_a", "to_node_id": 2}],
            {"mode": "all"})
        self.assertEqual(out["rejects"], [])
        op = service.plans.added[0]["ops"][0]
        self.assertEqual(op["label"], "📎 a.jpg → 目标")
        self.assertEqual(op["undo"], {"node_id": 1})

    def test_rename_attachment_enrich(self):
        service = make_service(nodes_with_attachments(), entries())
        out = service.build_plan("gardener", [
            {"kind": "rename_attachment", "attachment_id": "att_a", "name": "新名.jpg"}],
            {"mode": "all"})
        self.assertEqual(out["rejects"], [])
        op = service.plans.added[0]["ops"][0]
        self.assertEqual(op["node_name"], "a.jpg")
        self.assertEqual(op["undo"], {"name": "a.jpg"})

    def test_add_att_refs_enrich_skips_referenced(self):
        nodes = nodes_with_attachments()
        nodes[1].attachment_ids = ["att_a"]
        service = make_service(nodes, entries())
        out = service.build_plan("gardener", [
            {"kind": "add_att_refs", "source_id": 1, "target_id": 2}],
            {"mode": "all"})
        self.assertEqual(out["rejects"], [])
        op = service.plans.added[0]["ops"][0]
        self.assertEqual(op["attachment_ids"], ["att_b"])
        self.assertEqual(op["undo"], {"attachment_ids": ["att_b"], "target_id": 2})


class TestAttachmentUndo(unittest.TestCase):
    def test_move_attachment_undo(self):
        op = {"id": "op1", "kind": "move_attachment", "attachment_id": "att_a",
              "to_node_id": 2, "undo": {"node_id": 1}}
        conflicts, actions = gp.decide_undo([op], {"attachments": {"att_a": {"node_id": 2}}})
        self.assertEqual(conflicts, [])
        self.assertEqual(actions, [{"op_id": "op1", "kind": "move_attachment",
                                    "attachment_id": "att_a", "to_node_id": 1}])

    def test_move_attachment_undo_conflict_owner_changed(self):
        op = {"id": "op1", "kind": "move_attachment", "attachment_id": "att_a",
              "to_node_id": 2, "undo": {"node_id": 1}}
        conflicts, actions = gp.decide_undo([op], {"attachments": {"att_a": {"node_id": 3}}})
        self.assertEqual(actions, [])
        self.assertEqual(conflicts[0]["message"], "附件后来被移到别处，不覆盖你的改动")

    def test_rename_attachment_undo(self):
        op = {"id": "op1", "kind": "rename_attachment", "attachment_id": "att_a",
              "name": "新名.jpg", "undo": {"name": "a.jpg"}}
        conflicts, actions = gp.decide_undo([op], {"attachments": {"att_a": {"name": "新名.jpg"}}})
        self.assertEqual(conflicts, [])
        self.assertEqual(actions, [{"op_id": "op1", "kind": "rename_attachment",
                                    "attachment_id": "att_a", "name": "a.jpg"}])

    def test_rename_attachment_undo_conflict_name_changed(self):
        op = {"id": "op1", "kind": "rename_attachment", "attachment_id": "att_a",
              "name": "新名.jpg", "undo": {"name": "a.jpg"}}
        conflicts, actions = gp.decide_undo([op], {"attachments": {"att_a": {"name": "别的.jpg"}}})
        self.assertEqual(actions, [])
        self.assertEqual(conflicts[0]["message"], "附件后来又被改过名，不覆盖你的改动")

    def test_add_att_refs_undo(self):
        op = {"id": "op1", "kind": "add_att_refs", "target_id": 2,
              "attachment_ids": ["att_a", "att_b"], "undo": {"attachment_ids": ["att_a", "att_b"], "target_id": 2}}
        conflicts, actions = gp.decide_undo([op], {"nodes": {2: {"attachments": ["att_a", "att_b"]}}})
        self.assertEqual(conflicts, [])
        self.assertEqual(actions, [{"op_id": "op1", "kind": "add_att_refs",
                                    "attachment_ids": ["att_a", "att_b"], "target_id": 2}])

    def test_add_att_refs_undo_skips_when_refs_removed(self):
        op = {"id": "op1", "kind": "add_att_refs", "target_id": 2,
              "attachment_ids": ["att_a", "att_b"], "undo": {"attachment_ids": ["att_a", "att_b"], "target_id": 2}}
        conflicts, actions = gp.decide_undo([op], {"nodes": {2: {"attachments": []}}})
        self.assertEqual(conflicts, [])
        self.assertEqual(actions, [])


if __name__ == "__main__":
    unittest.main()
