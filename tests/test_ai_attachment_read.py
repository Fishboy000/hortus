# -*- coding: utf-8 -*-
"""read_attachment：只读纯文本附件、按需读、按范围读。

背景：模型原先只能看到附件名，想核对 .md / .txt 里的内容只能让用户贴。
新增工具的口径是「被动」——工具本身不提供目录级或批量入口，一次只读一个有界片段。
这里钉住四类边界：格式、范围、编码、长度窗口。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AppError, INVALID_ARG
from app.services.attachment_service import AttachmentService
from app.services.gardener_tools import GardenerTools
from app.services.reference_service import ReferenceService


def _node(nid, name, parent, att=()):
    return {"id": nid, "name": name, "type": "note", "parent_id": parent,
            "attachment_ids": list(att), "referenced_node_ids": [],
            "order": 0, "is_starred": False, "is_encrypted": False, "tags": []}


class _NodeSvc:
    def __init__(self, store):
        self.nodes = NodeRepo(store)
        self.contents = ContentRepo(store)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.att_root = root / "attachments"
        self.att_root.mkdir()
        atomic_write(root / "garden.json", {"nodes": [], "attachments": []})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(root / "garden.json", root / "node_contents.json")
        self.store.load()
        self.att = AttachmentService(self.store, self.att_root)
        self.tools = GardenerTools({
            "node": _NodeSvc(self.store), "search": None, "tag": None,
            "attachments": self.att,
            "reference": ReferenceService(NodeRepo(self.store), ContentRepo(self.store))})

    def tearDown(self):
        self.tmp.cleanup()

    def nodes(self, *rows):
        self.store.raw["nodes"].extend(rows)

    def entry(self, eid, rel, node_id=None, data=b"x"):
        path = self.att_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.store.raw["attachments"].append(
            {"id": eid, "relative_path": rel,
             "original_name": rel.rsplit("/", 1)[-1], "node_id": node_id})
        return path

    def read(self, args, allowed=None) -> dict:
        return self.tools.tool_read_attachment(args, allowed)


class TestReadText(Base):
    def test_reads_markdown_with_metadata(self):
        self.nodes(_node(1, "P", None))
        self.entry("att_a1", "p/读书笔记.md", 1, "第一行\n第二行".encode("utf-8"))
        out = self.read({"attachment_id": "att_a1"})
        self.assertEqual(out["name"], "读书笔记.md")
        self.assertEqual(out["suffix"], "md")
        self.assertEqual(out["node_id"], 1)
        self.assertEqual(out["node_name"], "P")
        self.assertEqual(out["content"], "第一行\n第二行")
        self.assertEqual(out["content_len"], 7)
        self.assertFalse(out["truncated"])
        self.assertIsNone(out["next_offset"])
        self.assertEqual(out["size"], len("第一行\n第二行".encode("utf-8")))

    def test_txt_with_gbk_falls_back(self):
        self.nodes(_node(1, "P", None))
        self.entry("att_a1", "p/old.txt", 1, "老文件".encode("gbk"))
        self.assertEqual(self.read({"attachment_id": "att_a1"})["content"], "老文件")

    def test_crlf_is_normalised(self):
        self.nodes(_node(1, "P", None))
        self.entry("att_a1", "p/a.md", 1, b"a\r\nb\rc")
        self.assertEqual(self.read({"attachment_id": "att_a1"})["content"], "a\nb\nc")

    def test_window_pages_by_chars(self):
        self.nodes(_node(1, "P", None))
        self.entry("att_a1", "p/a.md", 1, "0123456789".encode("utf-8"))
        out = self.read({"attachment_id": "att_a1", "offset": 4, "limit": 3})
        self.assertEqual(out["content"], "456")
        self.assertTrue(out["truncated"])
        self.assertEqual(out["next_offset"], 7)

    def test_dispatched_through_tool_map(self):
        """名字到实现的映射是 ai_service 唯一的入口，漏登记就等于工具不存在。"""
        self.nodes(_node(1, "P", None))
        self.entry("att_a1", "p/a.md", 1, b"hi")
        out = self.tools.run("read_attachment", {"attachment_id": "att_a1"}, None)
        self.assertEqual(out["content"], "hi")

    def test_limit_over_ceiling_is_rejected(self):
        self.nodes(_node(1, "P", None))
        self.entry("att_a1", "p/a.md", 1, b"x")
        with self.assertRaises(AppError) as ctx:
            self.read({"attachment_id": "att_a1", "limit": 6001})
        self.assertEqual(ctx.exception.code, INVALID_ARG)
        self.assertIn("6000", ctx.exception.message)

    def test_offset_beyond_length_is_rejected(self):
        self.nodes(_node(1, "P", None))
        self.entry("att_a1", "p/a.md", 1, b"abc")
        with self.assertRaises(AppError):
            self.read({"attachment_id": "att_a1", "offset": 99})

    def test_large_file_reports_truncated_head(self):
        self.nodes(_node(1, "P", None))
        self.entry("att_a1", "p/big.txt", 1, b"0123456789")
        with mock.patch("app.core.attachment_text.MAX_BYTES", 4):
            out = self.read({"attachment_id": "att_a1"})
        self.assertTrue(out.get("file_truncated"))
        self.assertEqual(out["content"], "0123")

    def test_capped_utf8_keeps_its_encoding(self):
        """2MB 切在多字节字符中间时，不能误判成 GBK 解出满屏乱码。"""
        self.nodes(_node(1, "P", None))
        self.entry("att_a1", "p/cn.txt", 1, "中文".encode("utf-8"))
        with mock.patch("app.core.attachment_text.MAX_BYTES", 4):
            out = self.read({"attachment_id": "att_a1"})
        self.assertEqual(out["content"], "中")
        self.assertTrue(out.get("file_truncated"))

    def test_capped_gbk_trims_partial_char(self):
        self.nodes(_node(1, "P", None))
        self.entry("att_a1", "p/old.txt", 1, "中文".encode("gbk"))
        with mock.patch("app.core.attachment_text.MAX_BYTES", 3):
            out = self.read({"attachment_id": "att_a1"})
        self.assertEqual(out["content"], "中")

    def test_oversized_name_cannot_eat_the_result_budget(self):
        """超长名字不该把正文挤出回灌预算；后缀必须在限长之前取。"""
        self.nodes(_node(1, "P", None))
        long_name = "名" * 3000 + ".md"   # 物理文件名保持短：Windows 不支持这么长的路径
        self.entry("att_long", "p/long.md", 1, b"x")
        self.store.raw["attachments"][-1]["original_name"] = long_name
        out = self.read({"attachment_id": "att_long"})
        self.assertEqual(out["suffix"], "md")
        self.assertLessEqual(len(out["name"]), 60)
        self.assertTrue(out["name"].endswith("…"))
        self.assertLess(len(json.dumps(out, ensure_ascii=False)), 8000)


class TestFormatBoundary(Base):
    def test_markdown_suffix_variants_are_text(self):
        self.nodes(_node(1, "P", None))
        self.entry("att_a1", "p/note.markdown", 1, b"# t")
        self.entry("att_a2", "p/NOTE.MD", 1, b"# t")
        self.assertEqual(self.read({"attachment_id": "att_a1"})["suffix"], "markdown")
        self.assertEqual(self.read({"attachment_id": "att_a2"})["suffix"], "md")

    def test_non_text_formats_are_refused(self):
        self.nodes(_node(1, "P", None))
        for aid, rel in (("att_p1", "p/a.pdf"), ("att_i1", "p/a.jpg"), ("att_o1", "p/a.docx")):
            self.entry(aid, rel, 1, b"x")
            with self.assertRaises(AppError) as ctx:
                self.read({"attachment_id": aid})
            self.assertIn("只能读", ctx.exception.message)

    def test_missing_id_points_at_list_attachments(self):
        with self.assertRaises(AppError) as ctx:
            self.read({})
        self.assertIn("list_attachments", ctx.exception.message)

    def test_unknown_id_is_rejected(self):
        with self.assertRaises(AppError):
            self.read({"attachment_id": "att_nope"})


class TestScopeAndDisk(Base):
    def test_out_of_scope_owner_is_refused(self):
        self.nodes(_node(1, "P", None), _node(3, "X", None))
        self.entry("att_a1", "x/a.md", 3, b"hello")
        with self.assertRaises(AppError) as ctx:
            self.read({"attachment_id": "att_a1"}, {1})
        self.assertIn("范围", ctx.exception.message)

    def test_reference_from_in_scope_node_is_allowed(self):
        self.nodes(_node(1, "P", None, att=["att_a1"]), _node(3, "X", None))
        self.entry("att_a1", "x/a.md", 3, b"hello")
        self.assertEqual(self.read({"attachment_id": "att_a1"}, {1})["content"], "hello")

    def test_orphan_attachment_is_out_of_scope_when_scoped(self):
        self.nodes(_node(1, "P", None))
        self.entry("att_free", "loose.md", None, b"hello")
        self.assertEqual(self.read({"attachment_id": "att_free"})["content"], "hello")
        with self.assertRaises(AppError):
            self.read({"attachment_id": "att_free"}, {1})

    def test_missing_file_is_reported(self):
        self.nodes(_node(1, "P", None))
        self.store.raw["attachments"].append(
            {"id": "att_ghost", "relative_path": "p/gone.md",
             "original_name": "gone.md", "node_id": 1})
        with self.assertRaises(AppError) as ctx:
            self.read({"attachment_id": "att_ghost"})
        self.assertIn("不在了", ctx.exception.message)

    def test_permission_error_gets_actionable_text(self):
        """真实库里确有读不了的附件（ACL / 占用）；英文 errno 对模型和用户都没用。"""
        self.nodes(_node(1, "P", None))
        self.entry("att_a1", "p/a.md", 1, b"x")
        with mock.patch("app.core.attachment_text.read_text",
                        side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaises(AppError) as ctx:
                self.read({"attachment_id": "att_a1"})
        self.assertIn("没有读取权限", ctx.exception.message)


if __name__ == "__main__":
    unittest.main()
