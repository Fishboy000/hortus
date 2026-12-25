"""移动类撤销 / 重做：节点换父级、附件换归属、附件引用改挂。

全部在临时目录跑，验证「撤销后现场真的回去了」，而不只是栈里少了一条。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.api.handlers import attachment_batch
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.services.attachment_dir_sync import AttachmentDirSync
from app.services.attachment_maintenance import AttachmentMaintenance
from app.services.attachment_ops import AttachmentOps
from app.services.attachment_refs import AttachmentRefs
from app.services.attachment_service import AttachmentService
from app.services.move_undo_service import MoveUndoService
from app.services.node_batch_service import NodeBatchService
from app.services.node_service import NodeService


class BaseUndo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.root = root
        self.att_root = root / "attachments"
        self.att_root.mkdir()
        atomic_write(root / "garden.json", {"nodes": [], "attachments": []})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(root / "garden.json", root / "node_contents.json")
        self.store.load()
        self.node_repo = NodeRepo(self.store)
        self.content_repo = ContentRepo(self.store)
        self.svc = AttachmentService(self.store, self.att_root,
                                     root / "attachments.index.json", {".trash"})
        self.maint = AttachmentMaintenance(self.svc)
        self.ops = AttachmentOps(self.store, self.svc, self.maint,
                                 {"deny_suffixes": ["exe"], "dup": "({n})"})
        self.refs = AttachmentRefs(self.store, self.svc)
        self.sync = AttachmentDirSync(self.store, self.att_root,
                                      {"archive_dir": ".trash"},
                                      on_changed=self.maint.rebuild)
        self.node_svc = NodeService(self.node_repo, self.content_repo, self.sync)
        self.batch = NodeBatchService(self.node_repo, self.content_repo, self.sync)
        self.undo = MoveUndoService(self.batch, self.ops, self.refs)

    def tearDown(self):
        self.tmp.cleanup()

    def mknode(self, name: str, parent=None) -> int:
        return self.node_svc.create_node(name, parent, "folder")["id"]

    def kids(self, parent) -> list[int]:
        return [n.id for n in self.node_repo.children_of(parent)]

    def mkatt(self, node_id: int, name: str = "图.txt") -> dict:
        src = self.root / f"src-{name}"
        src.write_text("x", encoding="utf-8")
        return self.ops.import_file(node_id, str(src), name=name)


class TestNodeUndo(BaseUndo):
    def test_single_move_undo_redo(self):
        root = self.mknode("根")
        a = self.mknode("A", root)
        b = self.mknode("B", root)
        c = self.mknode("C", root)
        before = self.undo.snapshot_nodes([c])

        self.node_svc.move_node(c, root, index=0)
        self.undo.record_node(before, [c], "移动「C」")
        self.assertEqual(self.kids(root), [c, a, b])

        self.undo.undo()
        self.assertEqual(self.kids(root), [a, b, c])
        self.assertTrue(self.undo.state()["can_redo"])

        self.undo.redo()
        self.assertEqual(self.kids(root), [c, a, b])
        self.assertTrue(self.undo.state()["can_undo"])

    def test_missing_node_snapshot_is_safe(self):
        """移动前快照不能把不存在的 id 变成 AttributeError，让上层误报内部错误。"""
        self.assertIsNone(self.undo.snapshot_node(99999999))
        self.assertEqual(self.undo.snapshot_nodes([99999999]), [])

    def test_two_step_redo_keeps_remaining_redo(self):
        """连续撤销两步后，重做第一步不能把第二步的 redo 记录清掉。"""
        root = self.mknode("根")
        a = self.mknode("A", root)
        b = self.mknode("B", root)
        c = self.mknode("C", root)

        before_c = self.undo.snapshot_nodes([c])
        self.node_svc.move_node(c, root, index=0)
        self.undo.record_node(before_c, [c], "移动「C」")

        before_b = self.undo.snapshot_nodes([b])
        self.node_svc.move_node(b, root, index=0)
        self.undo.record_node(before_b, [b], "移动「B」")

        self.assertEqual(self.kids(root), [b, c, a])
        self.undo.undo()
        self.undo.undo()
        self.assertEqual(self.kids(root), [a, b, c])

        self.undo.redo()
        self.assertEqual(self.kids(root), [c, a, b])
        self.assertTrue(self.undo.state()["can_redo"],
                        "重做一步后还有第二步可重做")
        self.undo.redo()
        self.assertEqual(self.kids(root), [b, c, a])

    def test_batch_move_restores_each_old_parent_and_order(self):
        p1 = self.mknode("甲")
        p2 = self.mknode("乙")
        a = self.mknode("A", p1)
        b = self.mknode("B", p2)
        x = self.mknode("X", p1)
        y = self.mknode("Y", p2)
        before = self.undo.snapshot_nodes([a, b])

        result = self.batch.move_nodes([a, b], p1, index=0)
        self.undo.record_node(before, result["moved"], "移动 2 个节点")
        self.assertEqual(self.kids(p1), [a, b, x])
        self.assertEqual(self.kids(p2), [y])

        self.undo.undo()
        self.assertEqual(self.kids(p1), [a, x])
        self.assertEqual(self.kids(p2), [b, y])

    def test_selected_child_does_not_enter_undo_description(self):
        """父子同时选中时只有父级真的被搬，描述里不能多写一条子级。"""
        p1 = self.mknode("甲")
        p2 = self.mknode("乙")
        parent = self.mknode("父", p1)
        child = self.mknode("子", parent)
        before = self.undo.snapshot_nodes([parent, child])

        result = self.batch.move_nodes([parent, child], p2)
        self.assertEqual(result["moved"], [parent])
        self.undo.record_node(before, result["moved"], "移动 1 个节点")
        placements = self.undo.stack._undo[-1]["undo"]["placements"]
        self.assertEqual([row["id"] for row in placements], [parent])

        self.undo.undo()
        self.assertEqual(self.kids(p1), [parent])
        self.assertEqual(self.kids(parent), [child])


class TestAttachmentUndo(BaseUndo):
    def test_attachment_move_undo_puts_file_and_owner_back(self):
        n1 = self.mknode("甲")
        n2 = self.mknode("乙")
        rec = self.mkatt(n1)
        old_rel = rec["rel"]
        before = self.undo.snapshot_attachment(rec["id"], [n2])

        self.ops.move(rec["id"], n2)
        self.undo.record_attachment(before, rec["id"], [n2], "移动附件")
        moved = self.ops.service.index_by_id()[rec["id"]]
        self.assertEqual(moved["node_id"], n2)
        self.assertFalse((self.att_root / old_rel).exists())

        self.undo.undo()
        back = self.ops.service.index_by_id()[rec["id"]]
        self.assertEqual(back["node_id"], n1)
        self.assertEqual(back["relative_path"], old_rel)
        self.assertTrue((self.att_root / old_rel).exists())

    def test_rehang_undo_restores_both_sides(self):
        n1 = self.mknode("甲")
        n2 = self.mknode("乙")
        n3 = self.mknode("丙")
        rec = self.mkatt(n1)
        self.refs.add(rec["id"], n2)
        before = self.refs.snapshot_refs([n2, n3])

        self.refs.rehang(rec["id"], n2, n3)
        self.undo.record_refs(before, self.refs.snapshot_refs([n2, n3]), "移动附件引用")
        self.assertNotIn(rec["id"], self.node_repo.get(n2).attachment_ids)
        self.assertIn(rec["id"], self.node_repo.get(n3).attachment_ids)

        self.undo.undo()
        self.assertIn(rec["id"], self.node_repo.get(n2).attachment_ids)
        self.assertNotIn(rec["id"], self.node_repo.get(n3).attachment_ids)

    def test_batch_attachment_move_is_one_undo_entry(self):
        n1 = self.mknode("甲")
        n2 = self.mknode("乙")
        one = self.mkatt(n1, "一.txt")
        two = self.mkatt(n1, "二.txt")
        api = SimpleNamespace(undo=self.undo, ops=self.ops)
        items = [{"id": rec["id"], "node_id": n2, "mode": "relocate",
                  "from_node_id": n1} for rec in (one, two)]

        result = attachment_batch.move_many(api, {"items": items})
        self.assertEqual(result["moved"], [one["id"], two["id"]])
        self.assertEqual(self.undo.state()["undo_count"], 1)
        for rec in (one, two):
            self.assertEqual(self.ops.service.index_by_id()[rec["id"]]["node_id"], n2)

        self.undo.undo()
        for rec in (one, two):
            back = self.ops.service.index_by_id()[rec["id"]]
            self.assertEqual(back["node_id"], n1)
            self.assertTrue((self.att_root / back["relative_path"]).exists())

    def test_batch_failure_keeps_moved_prefix_undoable(self):
        """第二条失败时，第一条已经搬了：它必须留下一条可撤销记录。"""
        n1 = self.mknode("甲")
        n2 = self.mknode("乙")
        one = self.mkatt(n1, "一.txt")
        two = self.mkatt(n1, "二.txt")
        api = SimpleNamespace(undo=self.undo, ops=self.ops)
        items = [{"id": rec["id"], "node_id": n2, "mode": "relocate",
                  "from_node_id": n1} for rec in (one, two)]
        real_move = self.ops.move

        def flaky(att_id, node_id, mode="relocate", from_node_id=None):
            if att_id == two["id"]:
                raise RuntimeError("模拟第二条搬失败")
            return real_move(att_id, node_id, mode, from_node_id)

        self.ops.move = flaky
        with self.assertRaises(RuntimeError):
            attachment_batch.move_many(api, {"items": items})
        self.assertEqual(self.undo.state()["undo_count"], 1)
        self.assertEqual(self.ops.service.index_by_id()[one["id"]]["node_id"], n2)

        self.ops.move = real_move
        self.undo.undo()
        back = self.ops.service.index_by_id()[one["id"]]
        self.assertEqual(back["node_id"], n1)
        self.assertTrue((self.att_root / back["relative_path"]).exists())

    def test_batch_duplicate_name_marks_failed_and_moves_rest(self):
        """批次里有一条撞名：其余照搬，撞名的记进 failed 不拖累整批，撤销仍记一条。"""
        n1 = self.mknode("甲")
        n2 = self.mknode("乙")
        one = self.mkatt(n1, "一.txt")
        clash = self.mkatt(n1, "重名.txt")
        self.mkatt(n2, "重名.txt")                 # 目标里已有同名
        three = self.mkatt(n1, "三.txt")
        api = SimpleNamespace(undo=self.undo, ops=self.ops)
        items = [{"id": rec["id"], "node_id": n2, "mode": "relocate",
                  "from_node_id": n1} for rec in (one, clash, three)]

        result = attachment_batch.move_many(api, {"items": items})

        self.assertEqual(result["moved"], [one["id"], three["id"]])
        self.assertEqual([row["id"] for row in result["failed"]], [clash["id"]])
        self.assertIn("已有同名附件", result["failed"][0]["message"])
        by_id = self.ops.service.index_by_id()
        self.assertEqual(by_id[one["id"]]["node_id"], n2)
        self.assertEqual(by_id[three["id"]]["node_id"], n2)
        self.assertEqual(by_id[clash["id"]]["node_id"], n1)   # 撞名的留在原地
        self.assertEqual(self.undo.state()["undo_count"], 1)

        self.undo.undo()
        self.assertEqual(self.ops.service.index_by_id()[one["id"]]["node_id"], n1)
        self.assertEqual(self.ops.service.index_by_id()[three["id"]]["node_id"], n1)

    def test_batch_all_duplicate_names_fails_without_undo(self):
        """整批全撞名：返回 failed 列表，moved 为空、不压撤销记录。"""
        n1 = self.mknode("甲")
        n2 = self.mknode("乙")
        clash = self.mkatt(n1, "重名.txt")
        self.mkatt(n2, "重名.txt")
        api = SimpleNamespace(undo=self.undo, ops=self.ops)
        items = [{"id": clash["id"], "node_id": n2, "mode": "relocate",
                  "from_node_id": n1}]

        result = attachment_batch.move_many(api, {"items": items})

        self.assertEqual(result["moved"], [])
        self.assertEqual([row["id"] for row in result["failed"]], [clash["id"]])
        self.assertEqual(self.undo.state()["undo_count"], 0)
        self.assertEqual(self.ops.service.index_by_id()[clash["id"]]["node_id"], n1)


if __name__ == "__main__":
    unittest.main()
