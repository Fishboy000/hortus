"""S4：新建笔记带正文 + 撤销比对正文 hash。

用临时目录建真库，覆盖五件事：body 落盘、空正文同旧、未改可撤、
改过拒撤且节点还在、已删按已撤处理；人格库父节点仍由 library_guard 拦。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core import gardener_plan as gp
from app.core.agent import plan_guard
from app.core.gardener_content_ops import GardenerContentOps
from app.core.gardener_plan_content import KIND_CREATE, shape
from app.core.gardener_plan_batch import expand_batches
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

    def make_create(self, text=None, extra=None) -> dict:
        item = {"kind": KIND_CREATE, "name": "随笔", "parent_id": None, "type": "note"}
        if text is not None:
            item["text"] = text
        item.update(extra or {})
        op, problem = shape(KIND_CREATE, item)
        self.assertIsNone(problem)
        op.update({"kind": KIND_CREATE, "id": "op1"})
        return op

    def body_of(self, node_id: int) -> str:
        return self.content_repo.get_record(node_id)[0]

    def undo(self, op: dict) -> tuple[list, list]:
        return gp.decide_undo([op], self.snap.build([op]))


class TestShape(Base):
    def test_text_kept_and_trimmed(self):
        op = self.make_create("  第一段\n\n第二段  ")
        self.assertEqual(op["text"], "第一段\n\n第二段")

    def test_empty_text_same_as_old(self):
        self.assertNotIn("text", self.make_create())
        self.assertNotIn("text", self.make_create("   "))

    def test_folder_with_text_rejected(self):
        item = {"name": "夹子", "type": "folder", "text": "正文"}
        op, problem = shape(KIND_CREATE, item)
        self.assertEqual(op, {})
        self.assertIn("文件夹", problem["reason"])


class TestCreateWithBody(Base):
    def test_body_lands_on_disk(self):
        op = self.make_create("井沿带正文建的第一步")
        self.ops.create(op)
        nid = op["undo"]["node_id"]
        self.assertEqual(self.body_of(nid), "井沿带正文建的第一步")
        self.assertIn("result_hash", op["undo"])

    def test_empty_body_creates_empty_note(self):
        op = self.make_create()
        self.ops.create(op)
        nid = op["undo"]["node_id"]
        self.assertEqual(self.body_of(nid), "")
        self.assertNotIn("result_hash", op["undo"])


class TestUndoCreate(Base):
    def _created(self, text="原始正文") -> dict:
        op = self.make_create(text)
        self.ops.create(op)
        return op

    def test_untouched_body_deletes_node(self):
        op = self._created()
        nid = op["undo"]["node_id"]
        conflicts, actions = self.undo(op)
        self.assertEqual(conflicts, [])
        self.assertEqual(actions[0]["node_id"], nid)
        self.ops.undo_create(actions[0])
        self.assertNotIn(nid, [n.id for n in self.node_repo.all()])

    def test_modified_body_refuses_and_keeps_node(self):
        op = self._created()
        nid = op["undo"]["node_id"]
        self.nodes.save_content(nid, "原始正文改了一个字")
        conflicts, actions = self.undo(op)
        self.assertEqual(actions, [])
        self.assertIn("改过", conflicts[0]["message"])
        self.assertIn(nid, [n.id for n in self.node_repo.all()])

    def test_node_already_gone_is_noop(self):
        op = self._created()
        self.nodes.delete_node(op["undo"]["node_id"])
        conflicts, actions = self.undo(op)
        self.assertEqual((conflicts, actions), ([], []))

    def test_empty_body_undo_matches_no_hash(self):
        op = self._created("")
        conflicts, actions = self.undo(op)
        self.assertEqual(conflicts, [])
        self.assertEqual(actions[0]["node_id"], op["undo"]["node_id"])


class TestBatchDedupe(unittest.TestCase):
    """同批多条新建只按「同父 + 同名 + 同类型」判重，parent_id=null 不互判。"""

    LIMIT = {"content": 60, "structure": 200}

    def make(self, name, parent, kind_folder="folder"):
        return {"kind": KIND_CREATE, "name": name, "parent_id": parent, "type": kind_folder}

    def sanitize(self, items):
        return gp.sanitize_ops(items, self.LIMIT)

    def test_25_distinct_names_all_kept(self):
        items = [self.make(f"骨架{i:02d}", 1038) for i in range(1, 26)]
        usable, rejects = self.sanitize(items)
        self.assertEqual((len(usable), len(rejects)), (25, 0))

    def test_null_parent_never_dedupes(self):
        usable, rejects = self.sanitize([self.make("生活", None), self.make("内心", None)])
        self.assertEqual((len(usable), len(rejects)), (2, 0))

    def test_true_duplicate_still_merged(self):
        usable, rejects = self.sanitize([self.make("生活", 1038), self.make("生活", 1038)])
        self.assertEqual((len(usable), len(rejects)), (1, 1))
        self.assertIn("同父同名同类型", rejects[0]["reason"])
        self.assertEqual(rejects[0]["index"], 2)
        self.assertEqual(rejects[0]["target_id"], 1038)

    def test_same_name_different_parent_or_type_kept(self):
        usable, _ = self.sanitize([self.make("生活", 1038), self.make("生活", 1039),
                                   self.make("生活", 1038, "note")])
        self.assertEqual(len(usable), 3)

    def test_other_kinds_keep_generic_reason(self):
        items = [{"kind": gp.KIND_ADD_TAG, "node_id": 1038, "tag": "标签"}] * 2
        usable, rejects = self.sanitize(items)
        self.assertEqual((len(usable), len(rejects)), (1, 1))
        self.assertEqual(rejects[0]["reason"], "与前面的条目重复")
        self.assertNotIn("同父", rejects[0]["reason"])
        self.assertEqual(rejects[0]["index"], 2)
        self.assertEqual(rejects[0]["target_id"], 1038)


class TestRenameBatchNoSilentDrop(unittest.TestCase):
    """批量改名：空名 / 缺名不再静默丢，一律进 rejects（复用现有文案）。"""

    NAMES = {1: "一", 2: "二", 3: "三"}

    def fate(self, new_names):
        raw = [{"kind": "rename_node", "node_ids": [1, 2, 3], "new_names": new_names}]
        return gp.sanitize_ops(expand_batches(raw, self.NAMES, {}),
                               {"content": 60, "structure": 200})

    def test_middle_blank_name_rejected_with_reason(self):
        usable, rejects = self.fate(["甲", "", "丙"])
        self.assertEqual((len(usable), len(rejects)), (2, 1))
        self.assertEqual(rejects[0]["reason"], "缺少 node_id 或新名字")
        self.assertEqual(rejects[0]["index"], 1)
        self.assertEqual(rejects[0]["sub"], 2)
        self.assertEqual(rejects[0]["target_id"], 2)

    def test_shorter_names_reject_extra_ids(self):
        usable, rejects = self.fate(["甲", "乙"])
        self.assertEqual((len(usable), len(rejects)), (2, 1))
        self.assertEqual(rejects[0]["reason"], "缺少 node_id 或新名字")
        self.assertEqual(rejects[0]["index"], 1)
        self.assertEqual(rejects[0]["sub"], 3)
        self.assertEqual(rejects[0]["target_id"], 3)
        self.assertEqual([o["name"] for o in usable], ["甲", "乙"])

    def test_all_blank_same_as_before(self):
        usable, rejects = self.fate(["", "  ", ""])
        self.assertEqual((len(usable), len(rejects)), (0, 1))
        self.assertEqual(rejects[0]["reason"], "缺少 node_id 或新名字")
        self.assertEqual(rejects[0]["index"], 1)
        self.assertNotIn("sub", rejects[0])
        self.assertNotIn("target_id", rejects[0])


if __name__ == "__main__":
    unittest.main()
