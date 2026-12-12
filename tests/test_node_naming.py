"""新建节点的同父同名校验：服务层拦截、快速笔记显式放行、计划期进 rejects。

口径：输入名字先 strip，库里名字精确比较（大小写敏感）；只有同父 + 同类型才算重名。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core.gardener_content_plan import GardenerContentPlan
from app.core.gardener_context import PlanCtx
from app.core.models import Node
from app.core.node_naming import find_conflict
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AI_NAME_EXISTS, NODE_NAME_EXISTS, AppError
from app.services.gardener_service import GardenerService
from app.services.node_service import NodeService
from app.services.quicknote_service import QuickNoteService
from app.services.trash_service import TrashService


class _Templates:
    def read(self) -> dict:
        return {"templates": []}


class _FakeNodes:
    def __init__(self, nodes: list):
        self.nodes = nodes

    def all(self) -> list:
        return self.nodes


class _FakeContents:
    def all_texts(self) -> dict:
        return {}

    def get_detail(self, node_id: int) -> dict:
        return {"content": ""}


class _FakeNodeService:
    def __init__(self, nodes: list):
        self.nodes = _FakeNodes(nodes)
        self.contents = _FakeContents()


class _FakeAttachments:
    def index_by_id(self) -> dict:
        return {}


class _FakePlans:
    def __init__(self):
        self.added: list[dict] = []

    def add(self, plan: dict) -> None:
        self.added.append(plan)


def _plan_service(nodes: list) -> GardenerService:
    service = GardenerService.__new__(GardenerService)
    service.node_service = _FakeNodeService(nodes)
    service.repo = service.node_service.nodes
    service.attachments = _FakeAttachments()
    service.content_plan = GardenerContentPlan(service.node_service, service.attachments)
    service.plans = _FakePlans()
    return service


class TestPureRule(unittest.TestCase):
    def test_conflict_strips_input_and_reports_parent(self):
        nodes = [Node(id=1, name="草稿箱", type="folder"),
                 Node(id=2, name="123", type="folder", parent_id=1)]
        self.assertEqual(find_conflict(" 123 ", 1, "folder", nodes), ("123", "草稿箱"))

    def test_case_sensitive(self):
        nodes = [Node(id=2, name="ABC", type="folder", parent_id=1)]
        self.assertIsNone(find_conflict("abc", 1, "folder", nodes))

    def test_same_name_different_type_is_allowed(self):
        nodes = [Node(id=2, name="123", type="folder", parent_id=1)]
        self.assertIsNone(find_conflict("123", 1, "note", nodes))


class TestCreateNode(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        atomic_write(root / "garden.json", {"nodes": [], "trash": []})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(root / "garden.json", root / "node_contents.json")
        self.store.load()
        self.svc = NodeService(NodeRepo(self.store), ContentRepo(self.store))
        self.folder = self.svc.create_node("草稿箱", None, "folder")

    def tearDown(self):
        self.tmp.cleanup()

    def test_duplicate_same_parent_and_type_rejected(self):
        self.svc.create_node("123", self.folder["id"], "folder")
        with self.assertRaises(AppError) as caught:
            self.svc.create_node("123", self.folder["id"], "folder")
        self.assertEqual(caught.exception.code, NODE_NAME_EXISTS)
        self.assertEqual(caught.exception.message,
                         "「草稿箱」下已有同名同类型的「123」，换一个名字或换个位置")

    def test_same_name_different_type_allowed(self):
        folder = self.svc.create_node("123", self.folder["id"], "folder")
        note = self.svc.create_node("123", self.folder["id"], "note")
        self.assertNotEqual(folder["id"], note["id"])

    def test_root_conflict_names_root(self):
        self.svc.create_node("根名", None, "note")
        with self.assertRaises(AppError) as caught:
            self.svc.create_node("根名", None, "note")
        self.assertIn("「根目录」下已有同名同类型的「根名」", caught.exception.message)

    def test_repeated_untitled_names_get_incrementing_suffixes(self):
        names = [self.svc.create_node(" 未命名 ", self.folder["id"], "folder")["name"]
                 for _ in range(3)]
        self.assertEqual(names, ["未命名 1", "未命名 2", "未命名 3"])

    def test_untitled_name_skips_occupied_suffixes(self):
        self.svc.create_node("未命名", self.folder["id"], "folder")
        self.svc.create_node("未命名 3", self.folder["id"], "folder")
        node = self.svc.create_node("未命名", self.folder["id"], "folder")
        self.assertEqual(node["name"], "未命名 2")

    def test_untitled_suffix_ignores_other_parents_and_types(self):
        other = self.svc.create_node("别处", None, "folder")
        self.svc.create_node("未命名 1", other["id"], "folder")
        self.svc.create_node("未命名 1", self.folder["id"], "note")
        names = [self.svc.create_node("未命名", self.folder["id"], "folder")["name"]
                 for _ in range(2)]
        self.assertEqual(names, ["未命名 1", "未命名 2"])

    def test_allow_duplicate_flag_is_explicit_escape_hatch(self):
        first = self.svc.create_node("同名", self.folder["id"], "note",
                                     allow_duplicate_names=True)
        second = self.svc.create_node("同名", self.folder["id"], "note",
                                      allow_duplicate_names=True)
        self.assertNotEqual(first["id"], second["id"])


class TestQuickNoteUnchanged(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        atomic_write(root / "garden.json", {"nodes": [], "trash": []})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(root / "garden.json", root / "node_contents.json")
        self.store.load()
        self.svc = NodeService(NodeRepo(self.store), ContentRepo(self.store))
        self.inbox = self.svc.create_node("草稿箱", None, "folder")
        self.qn = QuickNoteService(self.svc, _Templates(), self.inbox["id"])

    def tearDown(self):
        self.tmp.cleanup()

    def test_two_untitled_notes_keep_same_name_without_suffix(self):
        first = self.qn.submit("default", "", "---\n\n", self.inbox["id"])
        second = self.qn.submit("default", "", "---\n\n", self.inbox["id"])
        self.assertEqual(first["name"], "未命名记录")
        self.assertEqual(second["name"], "未命名记录")
        self.assertNotEqual(first["id"], second["id"])


class TestRenameUnchanged(unittest.TestCase):
    def test_rename_still_returns_ai_name_exists(self):
        nodes = [Node(id=1, name="草稿箱", type="folder"),
                 Node(id=2, name="123", type="folder", parent_id=1)]
        service = _plan_service(nodes)
        ctx = PlanCtx(None, nodes, {})
        with self.assertRaises(AppError) as caught:
            service._enrich_rename_node(ctx, {"kind": "rename_node", "node_id": 2,
                                              "name": "草稿箱"})
        self.assertEqual(caught.exception.code, AI_NAME_EXISTS)
        self.assertEqual(caught.exception.message, "已有同名节点「草稿箱」，不能重名")


class TestPlanTimeRejects(unittest.TestCase):
    NODES = [Node(id=1, name="草稿箱", type="folder"),
             Node(id=2, name="123", type="folder", parent_id=1)]

    def test_existing_name_goes_to_rejects(self):
        plan = _plan_service(list(self.NODES)).build_plan(
            "gardener",
            [{"kind": "create_node", "name": "123", "type": "folder",
              "parent_id": 1, "reason": "r"}],
            {"mode": "all"})
        self.assertEqual(plan["ops"], [])
        self.assertEqual(plan["rejects"], [{
            "index": 1, "target_id": 1, "kind": "create_node",
            "reason": "「草稿箱」下已有同名同类型的「123」，换一个名字或换个位置"}])

    def test_same_plan_duplicate_goes_to_rejects(self):
        plan = _plan_service(list(self.NODES)).build_plan(
            "gardener",
            [{"kind": "create_node", "name": "新名", "type": "note",
              "parent_id": 1},
             {"kind": "create_node", "name": "新名", "type": "note",
              "parent_id": 1}],
            {"mode": "all"})
        self.assertEqual(len(plan["ops"]), 1)
        self.assertEqual(plan["rejects"], [{
            "index": 2, "target_id": 1, "kind": "create_node",
            "reason": "与前面的同父同名同类型条目重复"}])


class TestTrashRestoreNotBlocked(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        atomic_write(root / "garden.json", {"nodes": [], "trash": []})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(root / "garden.json", root / "node_contents.json")
        self.store.load()
        self.nodes = NodeRepo(self.store)
        self.contents = ContentRepo(self.store)
        self.svc = NodeService(self.nodes, self.contents)
        self.trash = TrashService(self.nodes, self.contents)
        self.folder = self.svc.create_node("草稿箱", None, "folder")

    def tearDown(self):
        self.tmp.cleanup()

    def test_restore_allows_same_name_as_existing_node(self):
        old = self.svc.create_node("甲", self.folder["id"], "note")
        self.svc.delete_node(old["id"])
        self.svc.create_node("甲", self.folder["id"], "note")
        self.trash.restore(0)
        names = [n.name for n in self.nodes.all()
                 if n.parent_id == self.folder["id"]]
        self.assertEqual(names.count("甲"), 2)


if __name__ == "__main__":
    unittest.main()
