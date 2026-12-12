"""附件对账单测。

判据形状取自真实库（下面的节点名已脱敏，数字与结构未改）：
- 131/140 条「失效」其实是节点改名/移动后路径没跟着变，文件还在
- 9 条用反斜杠当分隔符
- 有同名文件（真实数据 1089 个文件里 1075 个不同名）
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.data.json_store import atomic_write
from app.data.repository import GardenStore
from app.services.attachment_service import (
    STATE_AMBIGUOUS,
    STATE_MISSING,
    STATE_OK,
    STATE_RELOCATED,
    AttachmentService,
    index_disk,
    judge,
    normalize_rel,
)


class TestHelpers(unittest.TestCase):
    def test_normalize_backslash(self):
        # 库里 9 条写成 旧事存档\校园旧事\...\大鼙鼓.jpg
        self.assertEqual(normalize_rel("a\\b\\c.jpg"), "a/b/c.jpg")

    def test_normalize_strips_slashes(self):
        self.assertEqual(normalize_rel("/a/b/"), "a/b")
        self.assertEqual(normalize_rel(""), "")
        self.assertEqual(normalize_rel(None), "")

    def test_index_disk_missing_root(self):
        by_name, total = index_disk(Path("这个目录不存在"))
        self.assertEqual(total, 0)
        self.assertEqual(by_name, {})


class BaseAtt(unittest.TestCase):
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

    def mkfile(self, rel: str) -> None:
        p = self.att_root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x", encoding="utf-8")

    def add_entry(self, eid: str, rel: str, node_id=None) -> dict:
        entry = {
            "id": eid,
            "relative_path": rel,
            "original_name": rel.replace("\\", "/").rsplit("/", 1)[-1],
            "node_id": node_id,
        }
        self.store.raw["attachments"].append(entry)
        return entry

    def add_node(self, nid: int, name: str, attachment_ids: list | None = None) -> None:
        self.store.raw["nodes"].append({
            "id": nid, "name": name, "type": "note",
            "attachment_ids": attachment_ids or [],
        })
        self.store.invalidate()

    def svc(self) -> AttachmentService:
        return AttachmentService(self.store, self.att_root)


class TestJudge(BaseAtt):
    def setUp(self):
        super().setUp()
        self.mkfile("日常琐记/a.jpg")
        self.by_name, _ = index_disk(self.att_root)

    def test_ok(self):
        item = judge({"id": "att_1", "relative_path": "日常琐记/a.jpg"},
                     self.att_root, self.by_name)
        self.assertEqual(item["state"], STATE_OK)
        self.assertEqual(item["actual"], "日常琐记/a.jpg")

    def test_relocated_when_record_path_wrong(self):
        # 脱敏样例：记的是旧节点路径，文件跟着节点移动到了别处
        self.mkfile("日常琐记/新位置/b.mp4")
        by_name, _ = index_disk(self.att_root)
        item = judge({"id": "att_2", "relative_path": "心境随笔/旧位置/b.mp4"},
                     self.att_root, by_name)
        self.assertEqual(item["state"], STATE_RELOCATED)
        self.assertEqual(item["actual"], "日常琐记/新位置/b.mp4")

    def test_ambiguous_when_same_name_twice(self):
        self.mkfile("甲/same.jpg")
        self.mkfile("乙/same.jpg")
        by_name, _ = index_disk(self.att_root)
        item = judge({"id": "att_3", "relative_path": "丙/same.jpg"},
                     self.att_root, by_name)
        self.assertEqual(item["state"], STATE_AMBIGUOUS)
        self.assertEqual(len(item["candidates"]), 2)

    def test_ambiguous_ranked_by_path_suffix(self):
        # 脱敏样例：日常琐记/乡间记事/夜里看星星/萤火虫.mp4
        # 候选一多了序号前缀但后缀一致，候选二只是同名 —— 前者必须排第一
        self.mkfile("日常琐记/3.鸡毛蒜皮/乡间记事/夜里看星星/萤火虫.mp4")
        self.mkfile("日常琐记/1.晒晒太阳/山里的房客/爬上树的虫/萤火虫.mp4")
        by_name, _ = index_disk(self.att_root)
        item = judge({"id": "att_f", "relative_path": "日常琐记/乡间记事/夜里看星星/萤火虫.mp4"},
                     self.att_root, by_name)
        self.assertEqual(item["state"], STATE_AMBIGUOUS)
        self.assertEqual(item["actual"],
                         "日常琐记/3.鸡毛蒜皮/乡间记事/夜里看星星/萤火虫.mp4")

    def test_missing_when_nowhere(self):
        item = judge({"id": "att_4", "relative_path": "日常琐记/没有这个.jpg"},
                     self.att_root, self.by_name)
        self.assertEqual(item["state"], STATE_MISSING)

    def test_empty_path_is_missing(self):
        item = judge({"id": "att_5", "relative_path": ""}, self.att_root, self.by_name)
        self.assertEqual(item["state"], STATE_MISSING)
        self.assertEqual(item["recorded"], "")

    def test_backslash_path_resolves(self):
        self.mkfile("旧事存档/x.jpg")
        by_name, _ = index_disk(self.att_root)
        item = judge({"id": "att_6", "relative_path": "旧事存档\\x.jpg"},
                     self.att_root, by_name)
        self.assertEqual(item["state"], STATE_OK)


class TestAudit(BaseAtt):
    def test_summary_counts(self):
        self.mkfile("a/ok.jpg")
        self.mkfile("b/moved.jpg")
        self.add_entry("att_ok", "a/ok.jpg")
        self.add_entry("att_moved", "旧路径/moved.jpg")
        self.add_entry("att_gone", "a/没有.jpg")
        report = self.svc().audit()
        self.assertEqual(report["total"], 3)
        self.assertEqual(report["states"][STATE_OK], 1)
        self.assertEqual(report["states"][STATE_RELOCATED], 1)
        self.assertEqual(report["states"][STATE_MISSING], 1)

    def test_only_problems_filters_items(self):
        self.mkfile("a/ok.jpg")
        self.add_entry("att_ok", "a/ok.jpg")
        self.add_entry("att_gone", "a/没有.jpg")
        self.assertEqual(len(self.svc().audit()["items"]), 1)
        self.assertEqual(len(self.svc().audit(only_problems=False)["items"]), 2)

    def test_dangling_ref_detected(self):
        self.mkfile("a/ok.jpg")
        self.add_entry("att_ok", "a/ok.jpg")
        self.add_node(1, "笔记", ["att_ok", "att_不存在"])
        refs = self.svc().audit()["dangling_refs"]
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0]["attachment_id"], "att_不存在")

    def test_ghost_attachment_detected(self):
        self.mkfile("a/ok.jpg")
        self.add_entry("att_ok", "a/ok.jpg", node_id=999)
        ghosts = self.svc().audit()["ghost_attachments"]
        self.assertEqual(len(ghosts), 1)
        self.assertEqual(ghosts[0]["node_id"], 999)

    def test_orphan_attachment_detected(self):
        self.mkfile("a/ok.jpg")
        self.mkfile("a/none.jpg")
        self.add_entry("att_used", "a/ok.jpg")
        self.add_entry("att_orphan", "a/none.jpg")
        self.add_node(1, "笔记", ["att_used"])
        report = self.svc().audit()
        self.assertEqual(report["orphan_attachments"], ["att_orphan"])

    def test_empty_store_does_not_crash(self):
        report = self.svc().audit()
        self.assertEqual(report["total"], 0)
        self.assertEqual(report["items"], [])
        self.assertEqual(report["dangling_refs"], [])

    def test_dirty_entry_skipped(self):
        # 顶层 attachments 混进字符串不能崩
        self.store.raw["attachments"].append("不是字典")
        self.add_entry("att_gone", "a/没有.jpg")
        self.assertEqual(self.svc().audit()["total"], 1)

    def test_missing_root_is_fatal_not_all_missing(self):
        # 附件按决定常驻 legacy，根目录没了不能判成「文件全丢」
        svc = AttachmentService(self.store, self.att_root / "不存在")
        self.add_entry("att_x", "a/b.jpg")
        report = svc.audit()
        self.assertFalse(report["root_exists"])
        self.assertIn("fatal", report)
        self.assertEqual(report["states"][STATE_MISSING], 0)
        self.assertEqual(report["items"], [])


if __name__ == "__main__":
    unittest.main()
