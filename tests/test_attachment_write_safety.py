# -*- coding: utf-8 -*-
"""附件写操作的落点安全：删 / 改名 / 移动只许动「这条记录自己的文件」。

只读预览允许翻同名候选（看清楚才好决定认不认领），动盘不行：
候选点错一次，兄弟节点的文件就进了回收站，而它的记录里还留着它。
全部在临时目录里造数据，绝不碰真实 attachments。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core.attachment import STATE_AMBIGUOUS, STATE_OK
from app.data.json_store import atomic_write
from app.data.repository import GardenStore
from app.errors import AppError
from app.services.attachment_maintenance import AttachmentMaintenance
from app.services.attachment_ops import AttachmentOps
from app.services.attachment_service import AttachmentService


class BaseWriteSafety(unittest.TestCase):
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

    def tearDown(self):
        self.tmp.cleanup()

    def add_node(self, nid, name, parent=None):
        self.store.raw["nodes"].append({"id": nid, "name": name, "parent_id": parent,
                                        "type": "note", "order": nid, "attachment_ids": []})
        self.store.invalidate()

    def mkfile(self, rel, text="x"):
        path = self.att / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def add_entry(self, att_id, rel, node_id=None):
        self.store.raw.setdefault("attachments", []).append(
            {"id": att_id, "original_name": rel.split("/")[-1], "node_id": node_id,
             "source_node_id": None, "relative_path": rel, "backups": []})
        self.store.persist_nodes()

    def state_of(self, att_id):
        items = self.svc.audit(only_problems=False)["items"]
        return next(it for it in items if it["id"] == att_id)


class TestDeleteTargetSafety(BaseWriteSafety):
    def test_delete_keeps_a_siblings_same_name_file(self):
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.add_node(3, "丙")
        self.mkfile("甲/a.jpg")
        self.mkfile("乙/a.jpg")
        self.add_entry("att_1", "甲/a.jpg", node_id=1)
        self.add_entry("att_ghost", "丙/a.jpg", node_id=3)
        self.assertEqual(self.state_of("att_ghost")["state"], STATE_AMBIGUOUS)

        with mock.patch("app.services.attachment_ops.to_recycle_bin") as recycled:
            res = self.ops.delete("att_ghost")

        recycled.assert_not_called()
        self.assertFalse(res["recycled"])
        self.assertTrue((self.att / "甲/a.jpg").is_file())
        self.assertTrue((self.att / "乙/a.jpg").is_file())
        self.assertNotIn("att_ghost", [e["id"] for e in self.svc.entries()])

    def test_delete_refuses_when_the_only_name_hit_belongs_to_another_record(self):
        # 冷索引下唯一同名命中会被自动判成 relocated，但那个文件是别人的正身
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.mkfile("甲/a.jpg")
        self.add_entry("att_1", "甲/a.jpg", node_id=1)
        self.add_entry("att_ghost", "乙/a.jpg", node_id=2)

        with mock.patch("app.services.attachment_ops.to_recycle_bin") as recycled:
            res = self.ops.delete("att_ghost")

        recycled.assert_not_called()
        self.assertFalse(res["recycled"])
        self.assertTrue((self.att / "甲/a.jpg").is_file())
        self.assertEqual(self.state_of("att_1")["state"], STATE_OK)

    def test_delete_still_recycles_records_sharing_one_file(self):
        # 历史遗留的重复记录（两条指着同一个文件）：删一条要把文件带走，不算越界
        self.add_node(1, "甲")
        self.mkfile("甲/a.jpg")
        self.add_entry("att_1", "甲/a.jpg", node_id=1)
        self.add_entry("att_2", "甲/a.jpg", node_id=1)

        with mock.patch("app.services.attachment_ops.to_recycle_bin",
                        side_effect=lambda p: p.unlink()):
            res = self.ops.delete("att_1")

        self.assertTrue(res["recycled"])
        self.assertEqual(sorted(res["removed"]), ["att_1", "att_2"])


class TestRenameMoveTargetSafety(BaseWriteSafety):
    def test_rename_and_move_refuse_an_unconfirmed_target(self):
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.add_node(3, "丙")
        self.mkfile("甲/a.jpg")
        self.mkfile("乙/a.jpg")
        self.add_entry("att_ghost", "丙/a.jpg", node_id=3)

        for call in (lambda: self.ops.rename("att_ghost", "新名.jpg"),
                     lambda: self.ops.move("att_ghost", 1)):
            with self.assertRaises(AppError) as ctx:
                call()
            self.assertEqual(ctx.exception.code, "ATTACHMENT_NOT_FOUND")
        self.assertTrue((self.att / "甲/a.jpg").is_file())
        self.assertTrue((self.att / "乙/a.jpg").is_file())

    def test_rename_ok_record_still_works(self):
        self.add_node(1, "甲")
        self.mkfile("甲/a.jpg")
        self.add_entry("att_1", "甲/a.jpg", node_id=1)

        res = self.ops.rename("att_1", "b.jpg")

        self.assertEqual(res["rel"], "甲/b.jpg")
        self.assertTrue((self.att / "甲/b.jpg").is_file())

    def test_preview_still_opens_the_candidate_for_inspection(self):
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.add_node(3, "丙")
        self.mkfile("甲/a.jpg")
        self.mkfile("乙/a.jpg")
        self.add_entry("att_ghost", "丙/a.jpg", node_id=3)

        path, state = self.svc.file_for("attachment://att_ghost")

        self.assertIsNotNone(path)
        self.assertEqual(state, STATE_AMBIGUOUS)
