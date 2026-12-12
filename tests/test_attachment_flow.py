# -*- coding: utf-8 -*-
"""附件系统端到端单测：索引重建 / 提案应用 / 目录同步 / 写操作。

全部在临时目录里造数据，绝不碰真实 attachments（17GB 家当）。
删除走 patch 掉的回收站替身——单测不能在系统回收站里留垃圾。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core.attachment import STATE_NEW, STATE_OK, STATE_RELOCATED, node_folder_map
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AppError
from app.services.attachment_dir_sync import AttachmentDirSync
from app.services.attachment_maintenance import AttachmentMaintenance
from app.services.attachment_ops import AttachmentOps
from app.services.attachment_refs import AttachmentRefs
from app.services.attachment_service import AttachmentService
from app.services.node_service import NodeService


class BaseFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.att_root = root / "attachments"
        self.att_root.mkdir()
        self.index = root / "attachments.index.json"
        atomic_write(root / "garden.json", {"nodes": [], "attachments": []})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(root / "garden.json", root / "node_contents.json")
        self.store.load()
        self.svc = AttachmentService(self.store, self.att_root, self.index, {".trash"})
        self.maint = AttachmentMaintenance(self.svc)
        options = {"deny_suffixes": ["exe"], "open_gap": 2.0, "dup": "({n})"}
        self.ops = AttachmentOps(self.store, self.svc, self.maint, options)
        self.sync = AttachmentDirSync(self.store, self.att_root,
                                      {"archive_dir": ".trash"},
                                      on_changed=self.maint.rebuild)

    def tearDown(self):
        self.tmp.cleanup()

    def add_node(self, nid: int, name: str, parent=None) -> None:
        self.store.raw["nodes"].append({
            "id": nid, "name": name, "parent_id": parent, "type": "note",
            "order": nid, "attachment_ids": [],
        })
        self.store.invalidate()

    def mkfile(self, rel: str, text: str = "x") -> Path:
        path = self.att_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def add_entry(self, eid: str, rel: str, node_id=None) -> dict:
        entry = {"id": eid, "relative_path": rel, "original_name": rel.rsplit("/", 1)[-1],
                 "node_id": node_id, "source_node_id": None, "backups": []}
        self.store.raw["attachments"].append(entry)
        return entry


class TestFolderMap(BaseFlow):
    def test_duplicate_sibling_gets_suffix(self):
        self.add_node(1, "甲")
        self.add_node(2, "甲")
        parts = node_folder_map(self.store.nodes)
        self.assertEqual(parts[1], ("甲",))
        self.assertEqual(parts[2], ("甲 (2)",))

    def test_child_inherits_parent_path(self):
        self.add_node(1, "父")
        self.add_node(2, "子", parent=1)
        self.assertEqual(node_folder_map(self.store.nodes)[2], ("父", "子"))


class TestMaintenance(BaseFlow):
    def test_rebuild_writes_index_with_fingerprint(self):
        self.mkfile("甲/a.jpg")
        self.add_node(1, "甲")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        result = self.maint.rebuild()
        self.assertEqual(result["indexed"], 1)
        data = self.svc.index_data()
        entry = data["entries"]["att_a"]
        self.assertEqual(entry["rel"], "甲/a.jpg")
        self.assertIn("ino", entry["fingerprint"])

    def test_apply_relocated_fixes_record(self):
        self.add_node(1, "甲")
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "旧位置/a.jpg", node_id=1)
        report = self.svc.audit()
        self.assertEqual(report["states"][STATE_RELOCATED], 1)
        item = next(it for it in report["items"] if it["id"] == "att_a")
        result = self.maint.apply([item])
        self.assertEqual(result["updated"], 1)
        self.assertEqual(self.svc.audit(only_problems=False)["states"][STATE_OK], 1)
        self.assertEqual(self.svc.index_by_id()["att_a"]["relative_path"], "甲/a.jpg")

    def test_apply_new_creates_record_with_owner(self):
        self.add_node(1, "甲")
        self.mkfile("甲/新.jpg")
        report = self.svc.audit()
        new = report["new_files"][0]
        self.assertEqual(new["suggested_node"], 1)
        result = self.maint.apply([{"state": STATE_NEW, "rel": new["rel"]}])
        self.assertEqual(result["created"], 1)
        entries = self.svc.entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["node_id"], 1)

    def test_apply_skips_missing(self):
        self.add_entry("att_gone", "没有/x.jpg")
        result = self.maint.apply([{"id": "att_gone", "state": "missing"}])
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(result["created"], 0)

    def test_count_map(self):
        self.add_node(1, "甲")
        self.add_entry("a", "甲/1.jpg", node_id=1)
        self.add_entry("b", "甲/2.jpg", node_id=1)
        self.assertEqual(self.svc.count_map(), {"1": 2})


class TestDirSync(BaseFlow):
    def test_rename_moves_dir_and_realigns_records(self):
        self.add_node(1, "甲")
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        old = self.sync.parts_of(1)
        self.store.raw["nodes"][0]["name"] = "甲2"
        self.store.invalidate()
        result = self.sync.sync(old, self.sync.parts_of(1))
        self.assertEqual(result["action"], "renamed")
        self.assertTrue((self.att_root / "甲2/a.jpg").is_file())
        self.assertFalse((self.att_root / "甲").exists())
        self.assertEqual(self.svc.entries()[0]["relative_path"], "甲2/a.jpg")

    def test_move_under_new_parent(self):
        self.add_node(1, "甲")
        self.add_node(2, "父")
        self.mkfile("甲/a.jpg")
        old = self.sync.parts_of(1)
        self.store.raw["nodes"][0]["parent_id"] = 2
        self.store.invalidate()
        self.sync.sync(old, self.sync.parts_of(1))
        self.assertTrue((self.att_root / "父/甲/a.jpg").is_file())

    def test_archive_moves_to_trash_dir(self):
        self.add_node(1, "甲")
        self.mkfile("甲/a.jpg")
        result = self.sync.archive(self.sync.parts_of(1))
        self.assertEqual(result["action"], "archived")
        self.assertFalse((self.att_root / "甲").exists())
        archived = list((self.att_root / ".trash").iterdir())
        self.assertEqual(len(archived), 1)

    def test_missing_dir_is_absent_not_error(self):
        self.add_node(1, "甲")
        result = self.sync.sync(("甲",), ("乙",))
        self.assertEqual(result["action"], "absent")


class TestOps(BaseFlow):
    def setUp(self):
        super().setUp()
        self.add_node(1, "甲")
        self.add_node(2, "乙")

    def test_open_denies_executable_suffix(self):
        self.mkfile("甲/evil.exe")
        self.add_entry("att_evil", "甲/evil.exe", node_id=1)
        with mock.patch("app.services.attachment_ops._launch") as launch:
            with self.assertRaises(AppError) as ctx:
                self.ops.open("att_evil")
        self.assertEqual(ctx.exception.code, "DENIED")
        launch.assert_not_called()

    def test_open_throttles_same_file(self):
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        with mock.patch("app.services.attachment_ops._launch"):
            self.ops.open("att_a")
            with self.assertRaises(AppError) as ctx:
                self.ops.open("att_a")
        self.assertEqual(ctx.exception.code, "RATE_LIMITED")

    def test_move_relocate_changes_file_and_owner(self):
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        result = self.ops.move("att_a", 2)
        self.assertTrue(result["changed"])
        self.assertTrue((self.att_root / "乙/a.jpg").is_file())
        entry = self.svc.index_by_id()["att_a"]
        self.assertEqual((entry["node_id"], entry["relative_path"]), (2, "乙/a.jpg"))

    def test_move_repoint_keeps_file(self):
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        self.ops.move("att_a", 2, "repoint")
        self.assertTrue((self.att_root / "甲/a.jpg").is_file())
        self.assertEqual(self.svc.index_by_id()["att_a"]["node_id"], 2)


    def test_rename_physical_file(self):
        self.mkfile("甲/old.jpg")
        self.add_entry("att_a", "甲/old.jpg", node_id=1)
        self.ops.rename("att_a", "new.jpg")
        self.assertTrue((self.att_root / "甲/new.jpg").is_file())
        entry = self.svc.index_by_id()["att_a"]
        self.assertEqual((entry["original_name"], entry["relative_path"]),
                         ("new.jpg", "甲/new.jpg"))

    def test_rename_rejects_existing_target(self):
        self.mkfile("甲/a.jpg")
        self.mkfile("甲/b.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        with self.assertRaises(AppError):
            self.ops.rename("att_a", "b.jpg")

    def test_delete_recycles_and_cleans_all_refs(self):
        path = self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        self.add_entry("att_ref", "甲/a.jpg", node_id=2)
        self.store.raw["nodes"][0]["attachment_ids"] = ["att_a"]
        self.store.invalidate()
        with mock.patch.object(self.ops, "to_bin",
                               side_effect=lambda p: p.unlink()) as recycled:
            result = self.ops.delete("att_a")
        recycled.assert_called_once()
        self.assertFalse(path.exists())
        self.assertEqual(result["removed"], ["att_a", "att_ref"])
        self.assertEqual(self.svc.entries(), [])
        self.assertEqual(self.store.nodes[0].attachment_ids, [])

    def test_delete_missing_record_only_drops_the_record(self):
        """文件早就没了（对账里的「删除记录」走这条）：只清记录与节点引用，不碰回收站。"""
        self.add_node(1, "甲")
        self.add_entry("att_gone", "甲/没了.jpg", node_id=1)
        self.store.raw["nodes"][0]["attachment_ids"] = ["att_gone"]
        self.store.invalidate()
        with mock.patch.object(self.ops, "to_bin") as recycled:
            result = self.ops.delete("att_gone")
        recycled.assert_not_called()
        self.assertFalse(result["recycled"])
        self.assertEqual(result["removed"], ["att_gone"])
        self.assertEqual(self.svc.entries(), [])
        self.assertEqual(self.store.nodes[0].attachment_ids, [])

    def test_import_copies_into_node_folder(self):
        source = Path(self.tmp.name) / "外部.jpg"
        source.write_text("hi", encoding="utf-8")
        result = self.ops.import_file(1, str(source))
        self.assertTrue((self.att_root / "甲/外部.jpg").is_file())
        self.assertEqual(self.svc.index_by_id()[result["id"]]["node_id"], 1)

    def test_import_rejects_missing_source(self):
        with self.assertRaises(AppError):
            self.ops.import_file(1, str(Path(self.tmp.name) / "没有.jpg"))

    def test_unknown_attachment_is_not_found(self):
        with self.assertRaises(AppError) as ctx:
            self.ops.delete("att_没有")
        self.assertEqual(ctx.exception.code, "ATTACHMENT_NOT_FOUND")


class TestNodeServiceWiring(BaseFlow):
    def test_rename_node_moves_folder(self):
        service = NodeService(NodeRepo(self.store), ContentRepo(self.store), self.sync)
        node = service.create_node("甲")
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=node["id"])
        service.update_node(node["id"], {"name": "甲2"})
        self.assertTrue((self.att_root / "甲2/a.jpg").is_file())
        self.assertEqual(self.svc.entries()[0]["relative_path"], "甲2/a.jpg")

    def test_move_files_false_keeps_folder(self):
        self.add_node(9, "父")
        parent = 9
        service = NodeService(NodeRepo(self.store), ContentRepo(self.store), self.sync)
        node = service.create_node("甲")
        self.mkfile("甲/a.jpg")
        service.move_node(node["id"], parent, move_files=False)
        self.assertTrue((self.att_root / "甲/a.jpg").is_file())


class TestAttachmentRefsMany(BaseFlow):
    """add_att_refs 服务层：批量加/摘引用的基本行为（不动盘、只改清单）。"""

    def setUp(self):
        super().setUp()
        self.refs = AttachmentRefs(self.store, self.svc)

    def _seed(self):
        self.add_node(1, "源")
        self.add_node(2, "目标")
        self.add_entry("att_a", "源/a.jpg", node_id=1)
        self.add_entry("att_b", "源/b.txt", node_id=1)
        self.store.invalidate()

    def test_add_many_skips_blank_duplicate_and_existing(self):
        self._seed()
        self.store.nodes[1].attachment_ids = ["att_b"]
        out = self.refs.add_many([" att_a ", "att_a", "", "att_b"], 2)
        self.assertTrue(out["changed"])
        self.assertEqual(out["added"], ["att_a"])
        self.assertEqual(self.store.nodes[1].attachment_ids, ["att_b", "att_a"])

    def test_add_many_skips_attachment_owned_by_target(self):
        self._seed()
        self.store.raw["attachments"][0]["node_id"] = 2
        self.store.invalidate()
        out = self.refs.add_many(["att_a"], 2)
        self.assertFalse(out["changed"])
        self.assertEqual(out["added"], [])
        self.assertEqual(self.store.nodes[1].attachment_ids, [])

    def test_add_many_noop_keeps_list(self):
        self._seed()
        self.store.nodes[1].attachment_ids = ["att_a", "att_b"]
        out = self.refs.add_many(["att_a", "att_b"], 2)
        self.assertFalse(out["changed"])
        self.assertEqual(out["added"], [])
        self.assertEqual(self.store.nodes[1].attachment_ids, ["att_a", "att_b"])

    def test_remove_many_drops_only_live_refs(self):
        self._seed()
        self.store.nodes[1].attachment_ids = ["att_a", "att_b"]
        out = self.refs.remove_many(["att_a", "缺失", ""], 2)
        self.assertTrue(out["changed"])
        self.assertEqual(out["removed"], ["att_a"])
        self.assertEqual(self.store.nodes[1].attachment_ids, ["att_b"])

    def test_remove_many_noop_when_nothing_matches(self):
        self._seed()
        self.store.nodes[1].attachment_ids = ["att_b"]
        out = self.refs.remove_many(["att_a"], 2)
        self.assertFalse(out["changed"])
        self.assertEqual(out["removed"], [])
        self.assertEqual(self.store.nodes[1].attachment_ids, ["att_b"])


if __name__ == "__main__":
    unittest.main()
