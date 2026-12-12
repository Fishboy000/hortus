# -*- coding: utf-8 -*-
"""回收站恢复 ↔ 附件目录：删除时归档走的那份目录，恢复时要跟着节点回家。

数据全部造在临时目录；没注入附件钩子的旧调用方（两参 TrashService）也在射程里。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.services.attachment_dir_sync import AttachmentDirSync
from app.services.attachment_maintenance import AttachmentMaintenance
from app.services.attachment_service import AttachmentService
from app.services.node_service import NodeService
from app.services.trash_service import TrashService


class BaseRestore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.att_root = root / "attachments"
        self.att_root.mkdir()
        atomic_write(root / "garden.json", {"nodes": [], "attachments": [], "trash": []})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(root / "garden.json", root / "node_contents.json")
        self.store.load()
        self.svc = AttachmentService(self.store, self.att_root,
                                     root / "attachments.index.json", {".trash"})
        self.maint = AttachmentMaintenance(self.svc)
        self.sync = AttachmentDirSync(self.store, self.att_root,
                                      {"archive_dir": ".trash"},
                                      on_changed=self.maint.rebuild)
        self.nodes = NodeService(NodeRepo(self.store), ContentRepo(self.store), self.sync)
        self.trash = TrashService(NodeRepo(self.store), ContentRepo(self.store), self.sync)

    def tearDown(self):
        self.tmp.cleanup()

    def mkfile(self, rel: str, text: str = "x") -> Path:
        path = self.att_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def make_node_with_file(self, name: str = "甲") -> int:
        node = self.nodes.create_node(name)
        self.mkfile(f"{name}/a.jpg", "one")
        self.store.raw["attachments"].append(
            {"id": "att_a", "relative_path": f"{name}/a.jpg", "original_name": "a.jpg",
             "node_id": node["id"], "source_node_id": None, "backups": []})
        self.store.persist_nodes()
        return node["id"]

    def archived_dirs(self) -> list[Path]:
        base = self.att_root / ".trash"
        return sorted(p for p in base.iterdir()) if base.is_dir() else []


class TestRestoreRoundTrip(BaseRestore):
    def test_restore_moves_archived_folder_back(self):
        node_id = self.make_node_with_file()
        self.nodes.delete_node(node_id)
        self.assertFalse((self.att_root / "甲").exists())
        self.assertEqual(self.svc.audit()["states"]["missing"], 1)

        result = self.trash.restore(0)

        self.assertEqual(result["attachment_dirs"], 1)
        self.assertTrue((self.att_root / "甲/a.jpg").is_file())
        states = self.svc.audit()["states"]
        self.assertEqual((states["missing"], states["relocated"], states["new"]), (0, 0, 0))

    def test_archive_sidecar_does_not_leak_into_library(self):
        """侧车只是路由信息，搬回来就该删，不然多出一个「磁盘有、库里没有」的文件。"""
        node_id = self.make_node_with_file()
        self.nodes.delete_node(node_id)
        self.assertTrue((self.archived_dirs()[0] / ".garden-archive.json").is_file())

        self.trash.restore(0)

        self.assertEqual(self.svc.audit()["new_files"], [])
        self.assertFalse((self.att_root / "甲" / ".garden-archive.json").exists())

    def test_restore_without_hook_keeps_node_restore(self):
        """两参的老调用方（没附件钩子）照样能恢复节点，只是不动目录。"""
        node_id = self.make_node_with_file()
        self.nodes.delete_node(node_id)
        plain = TrashService(NodeRepo(self.store), ContentRepo(self.store))

        result = plain.restore(0)

        self.assertEqual(len(result["restored"]), 1)
        self.assertEqual(result["attachment_dirs"], 0)
        self.assertFalse((self.att_root / "甲").exists())

    def test_purge_leaves_archive_alone(self):
        """彻底删除只清回收站条目，归档目录归用户自己处理，程序不碰。"""
        node_id = self.make_node_with_file()
        self.nodes.delete_node(node_id)

        self.trash.purge(0)

        self.assertEqual(len(self.archived_dirs()), 1)
        self.assertFalse((self.att_root / "甲").exists())

    def test_subtree_restores_in_one_move(self):
        """整棵子树删掉再恢复：子节点目录本来就在父目录里，跟着一起回家，不该被搬两次。"""
        parent = self.nodes.create_node("甲")
        child = self.nodes.create_node("子", parent["id"])
        self.mkfile("甲/root.jpg", "r")
        self.mkfile("甲/子/leaf.jpg", "l")
        self.store.raw["attachments"] = [
            {"id": "att_r", "relative_path": "甲/root.jpg", "original_name": "root.jpg",
             "node_id": parent["id"], "source_node_id": None, "backups": []},
            {"id": "att_l", "relative_path": "甲/子/leaf.jpg", "original_name": "leaf.jpg",
             "node_id": child["id"], "source_node_id": None, "backups": []}]
        self.store.persist_nodes()
        self.nodes.delete_node(parent["id"])
        self.assertFalse((self.att_root / "甲").exists())

        result = self.trash.restore(0)

        self.assertEqual(len(result["restored"]), 2)
        self.assertTrue((self.att_root / "甲/子/leaf.jpg").is_file())
        states = self.svc.audit()["states"]
        self.assertEqual((states["missing"], states["relocated"]), (0, 0))
        self.assertEqual(self.svc.audit()["new_files"], [])

    def test_restore_after_parent_renamed_follows_new_path(self):
        """删掉之后父节点又改名：归档件回的是「新位置」，记录也跟着改，不留在旧路径上等 missing。"""
        parent = self.nodes.create_node("旧父")
        node = self.nodes.create_node("甲", parent["id"])
        self.mkfile("旧父/甲/a.jpg", "one")
        self.store.raw["attachments"].append(
            {"id": "att_a", "relative_path": "旧父/甲/a.jpg", "original_name": "a.jpg",
             "node_id": node["id"], "source_node_id": None, "backups": []})
        self.store.persist_nodes()
        self.nodes.delete_node(node["id"])
        self.nodes.update_node(parent["id"], {"name": "新父"})

        self.trash.restore(0)

        self.assertTrue((self.att_root / "新父/甲/a.jpg").is_file())
        rec = self.store.raw["attachments"][0]
        self.assertEqual(rec["relative_path"], "新父/甲/a.jpg")
        self.assertEqual(self.svc.audit()["states"]["missing"], 0)


class TestRestoreGuards(BaseRestore):
    def test_taken_folder_is_not_overwritten(self):
        """目标位置已经有目录：宁可让归档继续躺着，也不往别人的目录里塞东西。"""
        node_id = self.make_node_with_file()
        self.nodes.delete_node(node_id)
        self.mkfile("甲/别人的.jpg", "other")

        with mock.patch.object(self.sync, "parts_of", return_value=("甲",)):
            result = self.sync.restore(node_id)

        self.assertEqual(result["action"], "occupied")
        self.assertTrue((self.att_root / "甲/别人的.jpg").is_file())
        self.assertEqual(len(self.archived_dirs()), 1)

    def test_deleted_node_has_no_parts(self):
        """节点已经不在树里就别猜路径——恢复流程只在节点回魂后才调这里。"""
        node_id = self.make_node_with_file()
        self.nodes.delete_node(node_id)
        self.assertEqual(self.sync.restore(node_id)["action"], "none")

    def test_broken_sidecar_is_ignored_not_fatal(self):
        node_id = self.make_node_with_file()
        self.nodes.delete_node(node_id)
        archived = self.archived_dirs()[0]
        (archived / ".garden-archive.json").write_text("{坏掉的 json", encoding="utf-8")

        with mock.patch.object(self.sync, "parts_of", return_value=("甲",)):
            self.assertEqual(self.sync.restore(node_id)["action"], "absent")

        self.assertTrue((archived / "a.jpg").is_file())


if __name__ == "__main__":
    unittest.main()
