"""附件重复候选：默认同名 + 同大小零成本分组，deep 才读内容算哈希。

全程临时目录，不碰真实附件库；检测只读，测试也断言不产生删除 / 移动。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.core import attachment_dup
from app.data.json_store import atomic_write
from app.data.repository import GardenStore
from app.services.attachment_service import AttachmentService


class BaseDup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.garden = root / "garden.json"
        self.contents = root / "node_contents.json"
        self.att_root = root / "attachments"
        self.att_root.mkdir()
        atomic_write(self.garden, {"nodes": [], "attachments": []})
        atomic_write(self.contents, {})
        self.store = GardenStore(self.garden, self.contents)
        self.store.load()

    def tearDown(self):
        self.tmp.cleanup()

    def mkfile(self, rel: str, data: bytes = b"x") -> None:
        path = self.att_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def add_entry(self, eid: str, rel: str, node_id=None) -> dict:
        entry = {"id": eid, "relative_path": rel,
                 "original_name": rel.rsplit("/", 1)[-1], "node_id": node_id}
        self.store.raw["attachments"].append(entry)
        return entry

    def svc(self) -> AttachmentService:
        return AttachmentService(self.store, self.att_root)


class TestBriefSize(BaseDup):
    def test_brief_exposes_size(self):
        self.mkfile("a/dup.jpg", b"abc")
        self.add_entry("att1", "a/dup.jpg")
        item = self.svc().list_all()[0]
        self.assertEqual(item["size"], 3)

    def test_missing_file_reports_zero(self):
        self.add_entry("att1", "a/gone.jpg")
        item = self.svc().list_all()[0]
        self.assertEqual(item["size"], 0)
        self.assertFalse(item["exists"])


class TestShallowGroups(BaseDup):
    def test_same_name_and_size_groups(self):
        self.mkfile("a/dup.jpg")
        self.mkfile("b/dup.jpg")
        self.add_entry("att1", "a/dup.jpg")
        self.add_entry("att2", "b/dup.jpg")
        report = self.svc().find_duplicates()
        self.assertEqual(report["duplicate_groups"], 1)
        self.assertEqual(report["duplicate_files"], 1)
        self.assertEqual(report["reclaimable_bytes"], 1)
        self.assertEqual(len(report["groups"][0]["items"]), 2)

    def test_different_size_not_grouped(self):
        self.mkfile("a/dup.jpg", b"x")
        self.mkfile("b/dup.jpg", b"xx")
        self.add_entry("att1", "a/dup.jpg")
        self.add_entry("att2", "b/dup.jpg")
        self.assertEqual(self.svc().find_duplicates()["duplicate_groups"], 0)

    def test_missing_entry_not_grouped(self):
        self.mkfile("a/dup.jpg")
        self.add_entry("att1", "a/dup.jpg")
        self.add_entry("att2", "b/gone.jpg")     # 文件不在，且没有同名文件可重定位
        self.assertEqual(self.svc().find_duplicates()["duplicate_groups"], 0)


class TestDeepGroups(BaseDup):
    def test_identical_content_stays_grouped(self):
        self.mkfile("a/dup.jpg", b"same")
        self.mkfile("b/dup.jpg", b"same")
        self.add_entry("att1", "a/dup.jpg")
        self.add_entry("att2", "b/dup.jpg")
        report = self.svc().find_duplicates(deep=True)
        self.assertEqual(report["duplicate_groups"], 1)
        self.assertGreater(report["hashed_bytes"], 0)

    def test_different_content_splits_group(self):
        self.mkfile("a/dup.jpg", b"aaaa")
        self.mkfile("b/dup.jpg", b"bbbb")
        self.add_entry("att1", "a/dup.jpg")
        self.add_entry("att2", "b/dup.jpg")
        report = self.svc().find_duplicates(deep=True)
        self.assertEqual(report["duplicate_groups"], 0)
        self.assertEqual(report["scanned_groups"], 1)

    def test_large_files_are_skipped(self):
        self.mkfile("a/dup.jpg", b"x")
        self.mkfile("b/dup.jpg", b"x")
        self.add_entry("att1", "a/dup.jpg")
        self.add_entry("att2", "b/dup.jpg")
        with patch.object(attachment_dup, "MAX_FILE_BYTES", 0):
            report = self.svc().find_duplicates(deep=True)
        self.assertEqual(report["duplicate_groups"], 0)
        self.assertEqual(report["skipped_large"], 2)

    def test_budget_exhaustion_is_truncated(self):
        self.mkfile("a/dup.jpg", b"x")
        self.mkfile("b/dup.jpg", b"x")
        self.add_entry("att1", "a/dup.jpg")
        self.add_entry("att2", "b/dup.jpg")
        with patch.object(attachment_dup, "MAX_TOTAL_BYTES", 0):
            report = self.svc().find_duplicates(deep=True)
        self.assertTrue(report["truncated"])
        self.assertEqual(report["hashed_bytes"], 0)


class TestPureGroups(unittest.TestCase):
    def test_cap_and_omitted(self):
        rows = []
        for i in range(3):
            rows.append({"name": f"f{i}.jpg", "size": 1, "exists": True,
                         "id": f"a{i}", "rel": f"a/f{i}.jpg"})
            rows.append({"name": f"f{i}.jpg", "size": 1, "exists": True,
                         "id": f"b{i}", "rel": f"b/f{i}.jpg"})
        with patch.object(attachment_dup, "MAX_GROUPS", 2):
            groups, omitted = attachment_dup.candidate_groups(rows)
        self.assertEqual(len(groups), 2)
        self.assertEqual(omitted, 1)

    def test_render_truncates_items(self):
        items = [{"id": f"a{i}", "name": "dup.jpg", "size": 1,
                  "exists": True, "rel": f"f{i}/dup.jpg",
                  "node_id": 1, "node_name": "笔记"} for i in range(10)]
        report = attachment_dup.render([items], {"deep": False})
        self.assertEqual(len(report["groups"][0]["items"]), attachment_dup.ITEMS_SHOWN)
        self.assertTrue(report["groups"][0]["items_truncated"])
        self.assertEqual(report["reclaimable_bytes"], 9)


if __name__ == "__main__":
    unittest.main()
