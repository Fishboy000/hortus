# -*- coding: utf-8 -*-
"""附件引用写操作：add_ref / remove_ref（attachment_ids 的显式引用，不动盘）。

对应 v1 的「添加到其他列表（引用）」与「仅移除引用」：
一份附件可以被多个节点同时引用，add_ref 只在目标节点的 attachment_ids 补 id，
物理文件、记录主归属 node_id、其它节点的引用一律不动。全部走临时目录，不碰真实附件。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.data.json_store import atomic_write
from app.data.repository import GardenStore
from app.errors import AppError
from app.services.attachment_maintenance import AttachmentMaintenance
from app.services.attachment_ops import AttachmentOps
from app.services.attachment_refs import AttachmentRefs
from app.services.attachment_service import AttachmentService


class BaseRef(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.att = root / "attachments"
        self.att.mkdir()
        self.index = root / "attachments.index.json"
        atomic_write(root / "garden.json", {"nodes": [], "attachments": []})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(root / "garden.json", root / "node_contents.json")
        self.store.load()
        self.svc = AttachmentService(self.store, self.att, self.index, {".trash"})
        self.maint = AttachmentMaintenance(self.svc)
        self.ops = AttachmentOps(self.store, self.svc, self.maint,
                                 {"dup": "({n})", "open_gap": 0.0})
        self.refs = AttachmentRefs(self.store, self.svc)

    def tearDown(self):
        self.tmp.cleanup()

    def add_node(self, nid, name, attachment_ids=None):
        self.store.raw["nodes"].append({"id": nid, "name": name, "parent_id": None,
                                        "type": "note", "order": nid,
                                        "attachment_ids": attachment_ids or []})
        self.store.invalidate()

    def mkfile(self, rel, text="x"):
        path = self.att / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def add_entry(self, att_id, rel, node_id=None, source_node_id=None):
        self.store.raw.setdefault("attachments", []).append(
            {"id": att_id, "original_name": rel.split("/")[-1], "node_id": node_id,
             "source_node_id": source_node_id, "relative_path": rel, "backups": []})
        self.store.persist_nodes()


class TestAddRef(BaseRef):
    def test_add_ref_appends_and_keeps_everything(self):
        self.add_node(1, "源")
        self.add_node(2, "引用方")
        self.mkfile("源/a.jpg")
        self.add_entry("att_1", "源/a.jpg", node_id=1)

        res = self.refs.add("att_1", 2)

        self.assertTrue(res["changed"])
        self.assertIn("att_1", self.store.nodes[1].attachment_ids)   # 节点 2 挂上了
        # 主归属不动、文件不动
        entry = self.svc.index_by_id()["att_1"]
        self.assertEqual(entry["node_id"], 1)
        self.assertTrue((self.att / "源/a.jpg").is_file())
        # 读侧能认这条引用（node_attachments 双口径之一）
        self.assertIn("att_1", [e["id"] for e in self.svc.node_attachments(2)])

    def test_add_ref_is_idempotent(self):
        self.add_node(1, "源")
        self.add_node(2, "引用方", attachment_ids=["att_1"])
        self.mkfile("源/a.jpg")
        self.add_entry("att_1", "源/a.jpg", node_id=1)

        res = self.refs.add("att_1", 2)

        self.assertFalse(res["changed"])
        self.assertEqual(self.store.nodes[1].attachment_ids, ["att_1"])

    def test_add_ref_rejects_missing_attachment(self):
        self.add_node(1, "引用方")
        with self.assertRaises(AppError):
            self.refs.add("att_nope", 1)

    def test_add_ref_rejects_missing_node(self):
        self.add_node(1, "源")
        self.mkfile("源/a.jpg")
        self.add_entry("att_1", "源/a.jpg", node_id=1)
        with self.assertRaises(AppError):
            self.refs.add("att_1", 999)

    def test_add_ref_back_to_stale_source_node_allowed(self):
        """移动过的记录：source_node_id 还留在旧节点上，但主归属是 node_id —— 旧节点仍可当引用目标。"""
        self.add_node(1, "约定")
        self.add_node(2, "懿~礼物")
        self.mkfile("懿~礼物/约定.mp4")
        self.add_entry("att_1", "懿~礼物/约定.mp4", node_id=2, source_node_id=1)

        res = self.refs.add("att_1", 1)

        self.assertTrue(res["changed"])
        old_node = next(n for n in self.store.nodes if n.id == 1)
        self.assertIn("att_1", old_node.attachment_ids)


class TestRemoveRef(BaseRef):
    def test_remove_ref_drops_only_the_ref(self):
        self.add_node(1, "源")
        self.add_node(2, "引用方", attachment_ids=["att_1"])
        self.mkfile("源/a.jpg")
        self.add_entry("att_1", "源/a.jpg", node_id=1)

        res = self.refs.remove("att_1", 2)

        self.assertTrue(res["changed"])
        self.assertEqual(self.store.nodes[1].attachment_ids, [])
        # 物理文件与记录都还在
        self.assertTrue((self.att / "源/a.jpg").is_file())
        self.assertIn("att_1", self.svc.index_by_id())

    def test_remove_ref_is_idempotent(self):
        self.add_node(1, "源")
        self.add_node(2, "引用方")
        self.mkfile("源/a.jpg")
        self.add_entry("att_1", "源/a.jpg", node_id=1)

        res = self.refs.remove("att_1", 2)

        self.assertFalse(res["changed"])

    def test_remove_ref_rejects_missing_node(self):
        with self.assertRaises(AppError):
            self.refs.remove("att_1", 999)


class TestDeleteSemantics(BaseRef):
    """删除附件（主归属处）要连带清引用并返回受影响位置清单；引用处走 refs.remove。"""

    def test_delete_owner_recycles_and_reports_refs(self):
        self.add_node(1, "源")
        self.add_node(2, "引用方", attachment_ids=["att_1"])
        self.mkfile("源/a.jpg")
        self.add_entry("att_1", "源/a.jpg", node_id=1)

        with unittest.mock.patch("app.services.attachment_ops.to_recycle_bin",
                                 side_effect=lambda p: p.unlink()):
            res = self.ops.delete("att_1")

        self.assertTrue(res["recycled"])
        self.assertFalse((self.att / "源/a.jpg").is_file())      # 文件进回收站
        self.assertNotIn("att_1", self.svc.index_by_id())        # 记录删了
        self.assertEqual(self.store.nodes[1].attachment_ids, [])  # 引用也清了
        # refs 返回受影响位置清单（供前端确认提示）
        self.assertEqual([r["node_id"] for r in res["refs"]], [2])

    def test_delete_without_refs_reports_empty(self):
        self.add_node(1, "源")
        self.mkfile("源/a.jpg")
        self.add_entry("att_1", "源/a.jpg", node_id=1)

        with unittest.mock.patch("app.services.attachment_ops.to_recycle_bin",
                                 side_effect=lambda p: p.unlink()):
            res = self.ops.delete("att_1")

        self.assertTrue(res["recycled"])
        self.assertEqual(res["refs"], [])


class TestRefFlag(BaseRef):
    """node_attachments / list_all 返回的条目要带 is_ref 标记，供前端区分显示。"""

    def test_owner_is_not_ref(self):
        self.add_node(1, "源")
        self.mkfile("源/a.jpg")
        self.add_entry("att_1", "源/a.jpg", node_id=1)

        items = self.svc.node_attachments(1)
        self.assertEqual(len(items), 1)
        self.assertFalse(items[0]["is_ref"])

    def test_ref_location_is_marked_ref(self):
        self.add_node(1, "源")
        self.add_node(2, "引用方", attachment_ids=["att_1"])
        self.mkfile("源/a.jpg")
        self.add_entry("att_1", "源/a.jpg", node_id=1)

        items = self.svc.node_attachments(2)
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["is_ref"])

    def test_list_all_marks_ref_when_scoped(self):
        self.add_node(1, "源")
        self.add_node(2, "引用方", attachment_ids=["att_1"])
        self.mkfile("源/a.jpg")
        self.add_entry("att_1", "源/a.jpg", node_id=1)

        items = self.svc.list_all(node_id=2)
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["is_ref"])

    def test_legacy_node_id_none_uses_source_node_id(self):
        """老数据 node_id 为空、归属在 source_node_id：主归属节点下不算引用。"""
        self.add_node(1, "源", attachment_ids=["att_1"])
        self.mkfile("源/a.jpg")
        self.add_entry("att_1", "源/a.jpg", node_id=None, source_node_id=1)

        items = self.svc.node_attachments(1)
        self.assertEqual(len(items), 1)
        self.assertFalse(items[0]["is_ref"])   # 主归属处是「原始」，不是引用
        self.assertEqual(items[0]["node_name"], "源")

    def test_legacy_node_id_none_is_ref_elsewhere(self):
        """老数据（node_id 空、source_node_id 指向源）被别的节点引用时，引用方标 is_ref。"""
        self.add_node(1, "源", attachment_ids=["att_1"])
        self.add_node(2, "引用方", attachment_ids=["att_1"])
        self.mkfile("源/a.jpg")
        self.add_entry("att_1", "源/a.jpg", node_id=None, source_node_id=1)

        items = self.svc.node_attachments(2)
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["is_ref"])    # 引用方视角是引用
        self.assertEqual(items[0]["node_name"], "源")

    def test_list_all_unscoped_never_marks_ref(self):
        """全库视图（view_node_id=None）没有「从哪个节点看」的上下文，不该标引用。"""
        self.add_node(1, "源", attachment_ids=["att_1"])
        self.mkfile("源/a.jpg")
        self.add_entry("att_1", "源/a.jpg", node_id=None, source_node_id=1)

        items = self.svc.list_all(node_id=None)
        self.assertEqual(len(items), 1)
        self.assertFalse(items[0]["is_ref"])


if __name__ == "__main__":
    unittest.main()
