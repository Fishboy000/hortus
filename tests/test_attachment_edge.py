# -*- coding: utf-8 -*-
"""附件系统边界单测：脏提案 / 目录合并 / 改名与删除的边角情况。

配套 docs/08 的重构口径：磁盘是真相，指不到真实文件的提案一律不落地。
全部在临时目录里造数据，绝不碰真实 attachments（17GB 家当）。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core.attachment import (
    STATE_MISSING,
    STATE_NEW,
    STATE_RELOCATED,
    dup_tag,
    sanitize_folder_name,
)
from app.data.attachment_files import scan_disk, unique_path
from app.data.json_store import atomic_write
from app.data.repository import GardenStore
from app.errors import AppError
from app.services.attachment_dir_sync import AttachmentDirSync
from app.services.attachment_maintenance import AttachmentMaintenance
from app.services.attachment_ops import AttachmentOps
from app.services.attachment_service import AttachmentService


class TestNaming(unittest.TestCase):
    """纯函数：目录名与重名后缀。"""

    def test_reserved_device_names_get_prefix(self):
        for raw, want in (("CON", "_CON"), ("nul", "_nul"), ("Com1", "_Com1"),
                          ("LPT9", "_LPT9")):
            self.assertEqual(sanitize_folder_name(raw), want)

    def test_normal_names_untouched(self):
        self.assertEqual(sanitize_folder_name("2026 年报"), "2026 年报")
        self.assertEqual(sanitize_folder_name("a.b."), "a.b")
        self.assertEqual(sanitize_folder_name("含:冒号"), "含_冒号")
        self.assertEqual(sanitize_folder_name(""), "unnamed")

    def test_dup_tag_degrades_instead_of_looping(self):
        self.assertEqual(dup_tag("({n})", 2), "(2)")
        self.assertEqual(dup_tag("(copy)", 3), "(copy) (3)")     # 模板不含 {n}
        self.assertEqual(dup_tag("({n}{z})", 4), "(4)")           # 占位符写坏了
        self.assertEqual(dup_tag("", 5), "(5)")

    def test_unique_path_handles_dotfile_and_bare_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / ".gitignore").write_text("x", encoding="utf-8")
            (folder / "README").write_text("x", encoding="utf-8")
            self.assertEqual(unique_path(folder, ".gitignore").name, ".gitignore (2)")
            self.assertEqual(unique_path(folder, "README").name, "README (2)")
            self.assertEqual(unique_path(folder, "新文件.txt").name, "新文件.txt")


class TestScanDisk(unittest.TestCase):
    def test_skips_excluded_dirs_and_unreadable_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "甲").mkdir()
            (root / ".trash").mkdir()
            (root / "甲/a.jpg").write_text("x", encoding="utf-8")
            (root / ".trash/b.jpg").write_text("x", encoding="utf-8")
            with mock.patch("app.data.attachment_files.fingerprint",
                            side_effect=OSError("占用")):
                skipped, _ = scan_disk(root, {".trash"})
            self.assertEqual(skipped, {})
            disk, total = scan_disk(root, {".trash"})
            self.assertEqual((total, sorted(disk)), (1, ["甲/a.jpg"]))

    def test_missing_root_returns_empty_not_crash(self):
        disk, total = scan_disk(Path(tempfile.gettempdir()) / "没有这个目录-附件")
        self.assertEqual((disk, total), ({}, 0))


class BaseEdge(unittest.TestCase):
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
        options = {"deny_suffixes": ["exe"], "open_gap": 2.0, "dup": "({n})",
                   "archive_dir": ".trash"}
        self.ops = AttachmentOps(self.store, self.svc, self.maint, options)
        self.sync = AttachmentDirSync(self.store, self.att_root, options,
                                      on_changed=self.maint.rebuild)
        self.add_node(1, "甲")
        self.add_node(2, "乙")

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


class TestApplyGuards(BaseEdge):
    """对账面板发来的提案可能过期或脏：应用侧必须自己复核磁盘。"""

    def test_relocate_to_nonexistent_path_is_skipped(self):
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        res = self.maint.apply([{"id": "att_a", "state": STATE_RELOCATED,
                                 "actual": "乙/早就没了.jpg"}])
        self.assertEqual((res["updated"], res["skipped"]), (0, 1))
        self.assertEqual(self.svc.entries()[0]["relative_path"], "甲/a.jpg")

    def test_unknown_id_counts_as_skipped(self):
        self.mkfile("乙/b.jpg")
        res = self.maint.apply([{"id": "att_没有", "state": STATE_RELOCATED,
                                 "actual": "乙/b.jpg"}])
        self.assertEqual((res["updated"], res["created"], res["skipped"]), (0, 0, 1))

    def test_missing_state_never_applied(self):
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        res = self.maint.apply([{"id": "att_a", "state": STATE_MISSING, "actual": ""}])
        self.assertEqual(res["skipped"], 1)
        self.assertEqual(self.svc.entries()[0]["relative_path"], "甲/a.jpg")

    def test_new_proposal_twice_creates_one_record(self):
        self.mkfile("乙/新.jpg")
        proposal = {"state": STATE_NEW, "rel": "乙/新.jpg"}
        self.assertEqual(self.maint.apply([proposal])["created"], 1)
        self.assertEqual(self.maint.apply([proposal])["created"], 0)
        self.assertEqual(len(self.svc.entries()), 1)

    def test_new_proposal_for_recorded_path_is_skipped(self):
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        res = self.maint.apply([{"state": STATE_NEW, "rel": "甲/a.jpg"}])
        self.assertEqual((res["created"], res["skipped"]), (0, 1))

    def test_new_proposal_respects_chosen_node(self):
        self.mkfile("乙/新.jpg")
        self.maint.apply([{"state": STATE_NEW, "rel": "乙/新.jpg", "node_id": 1}])
        self.assertEqual(self.svc.entries()[0]["node_id"], 1)

    def test_apply_is_denied_when_root_missing(self):
        self.mkfile("乙/b.jpg")
        proposals = [{"state": STATE_NEW, "rel": "乙/b.jpg"}]
        with mock.patch.object(Path, "is_dir", return_value=False):
            with self.assertRaises(AppError) as ctx:
                self.maint.apply(proposals)
        self.assertEqual(ctx.exception.code, "DENIED")

    def test_empty_proposals_rejected(self):
        with self.assertRaises(AppError):
            self.maint.apply([])


class TestMergeRealign(BaseEdge):
    def test_merge_into_existing_folder_realigns_records(self):
        self.mkfile("甲/a.jpg", "新内容")
        self.mkfile("目标/a.jpg", "旧内容")          # 手动在盘上撞名
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        result = self.sync.sync(("甲",), ("目标",))
        self.assertEqual(result["action"], "merged")
        self.assertEqual(result["moved"], 1)
        entry = self.svc.entries()[0]
        self.assertTrue(entry["relative_path"].endswith("a (2).jpg"))
        self.assertTrue((self.att_root / entry["relative_path"]).is_file())
        report = self.svc.audit()
        self.assertEqual(report["states"][STATE_RELOCATED], 0)
        self.assertEqual(report["states"][STATE_MISSING], 0)

    def test_plain_rename_keeps_file_name(self):
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        self.sync.sync(("甲",), ("丙",))
        self.assertEqual(self.svc.entries()[0]["relative_path"], "丙/a.jpg")


class TestOpsEdges(BaseEdge):
    def test_move_to_same_node_does_not_duplicate_file(self):
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        self.ops.move("att_a", 1)
        self.assertEqual(self.svc.entries()[0]["relative_path"], "甲/a.jpg")
        self.assertEqual(sorted(p.name for p in (self.att_root / "甲").iterdir()),
                         ["a.jpg"])

    def test_move_to_unknown_node_rejected(self):
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        with self.assertRaises(AppError) as ctx:
            self.ops.move("att_a", 999)
        self.assertEqual(ctx.exception.code, "NODE_NOT_FOUND")

    def test_rename_only_case_is_allowed(self):
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        self.ops.rename("att_a", "A.jpg")
        self.assertEqual(self.svc.entries()[0]["relative_path"], "甲/A.jpg")

    def test_rename_strips_path_separators(self):
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        self.ops.rename("att_a", "../逃逸/名字.jpg")
        entry = self.svc.entries()[0]
        # sanitize 把 / 换成 _，前导点再被剥掉——分隔符一个都不剩，文件留在原目录
        self.assertEqual(entry["relative_path"], "甲/_逃逸_名字.jpg")
        self.assertTrue((self.att_root / entry["relative_path"]).is_file())
        self.assertFalse((self.att_root / "逃逸").exists())

    def test_rename_rejects_other_existing_name(self):
        self.mkfile("甲/a.jpg")
        self.mkfile("甲/b.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        with self.assertRaises(AppError) as ctx:
            self.ops.rename("att_a", "b.jpg")
        self.assertEqual(ctx.exception.code, "INVALID_ARG")
        self.assertTrue((self.att_root / "甲/a.jpg").is_file())

    def test_delete_when_file_already_gone_still_cleans_records(self):
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        (self.att_root / "甲/a.jpg").unlink()
        with mock.patch("app.services.attachment_ops.to_recycle_bin") as recycled:
            result = self.ops.delete("att_a")
        recycled.assert_not_called()
        self.assertFalse(result["recycled"])
        self.assertEqual(self.svc.entries(), [])

    def test_archived_file_not_resolvable_by_name(self):
        self.mkfile(".trash/a.jpg")                 # 归档区：删除节点后的去处
        with self.assertRaises(AppError) as ctx:
            self.ops.open("a.jpg")
        self.assertEqual(ctx.exception.code, "ATTACHMENT_NOT_FOUND")

    def test_ref_cannot_escape_attachment_root(self):
        outside = Path(self.tmp.name) / "outside.jpg"
        outside.write_text("x", encoding="utf-8")
        with self.assertRaises(AppError) as ctx:
            self.ops.open("../outside.jpg")
        self.assertEqual(ctx.exception.code, "ATTACHMENT_NOT_FOUND")

    def test_badge_counts_survive_missing_index_file(self):
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        self.add_entry("att_b", "乙/b.jpg", node_id=1)
        self.add_entry("att_c", "乙/c.jpg", node_id=None)
        self.assertEqual(self.svc.count_map(), {"1": 2})

    def test_list_all_keyword_matches_case_insensitively(self):
        self.mkfile("甲/Pic.jpg")
        self.add_entry("att_a", "甲/Pic.jpg", node_id=1)
        self.assertEqual([it["name"] for it in self.svc.list_all(1, False, "pic")],
                         ["Pic.jpg"])


if __name__ == "__main__":
    unittest.main()
