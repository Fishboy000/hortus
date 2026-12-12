"""get_note 字符区间：默认行为不变、分段能拼回全文、边界明确拒绝。"""

import json
import unittest

from app.config import CONFIG
from app.core.ai_tools import clip
from app.core.gardener_read import MAX_NOTE_READ, note_window
from app.errors import AppError
from app.services.gardener_tools import GardenerTools

DEFAULT = CONFIG["ai_note_read_chars"]
TEXT = "".join(f"第{i:06d}段。甲乙" for i in range(20000))   # 约 22 万字


class _Nodes:
    def all(self):
        return []


class _NodeService:
    nodes = _Nodes()

    def __init__(self, text):
        self.text = text

    def get_detail(self, node_id):
        return {"content": self.text, "path": [], "locked": False,
                "node": {"name": "长文", "type": "note", "tags": []}}


class _Attachments:
    def __init__(self, entries=None):
        self._entries = entries or []

    def count_map(self):
        owned = [e for e in self._entries if e.get("node_id") == 1]
        return {"1": len(owned)} if owned else {}

    def entries(self):
        return self._entries


class _Reference:
    def outlinks(self, node_id):
        return {"items": []}


def _tools(text, entries=None):
    return GardenerTools({"node": _NodeService(text), "search": None, "tag": None,
                          "attachments": _Attachments(entries),
                          "reference": _Reference()})


class TestNoteWindow(unittest.TestCase):
    def test_short_note_default_unchanged(self):
        out = note_window("短文", {}, DEFAULT)
        self.assertEqual(out["content"], "短文")
        self.assertEqual(out["offset"], 0)
        self.assertFalse(out["truncated"])
        self.assertIsNone(out["next_offset"])

    def test_long_note_default_still_first_chunk(self):
        out = note_window(TEXT, {}, DEFAULT)
        self.assertEqual(out["content"], TEXT[:DEFAULT])
        self.assertTrue(out["truncated"])
        self.assertEqual(out["next_offset"], DEFAULT)

    def test_later_range_reaches_after_200k(self):
        out = note_window(TEXT, {"offset": 200000, "limit": 6000}, DEFAULT)
        self.assertEqual(out["content"], TEXT[200000:206000])
        self.assertTrue(out["truncated"])
        self.assertEqual(out["next_offset"], 206000)

    def test_chunks_reassemble_full_text(self):
        chunks, offset = [], 0
        while True:
            out = note_window(TEXT, {"offset": offset, "limit": MAX_NOTE_READ}, DEFAULT)
            chunks.append(out["content"])
            if not out["truncated"]:
                break
            offset = out["next_offset"]
        self.assertEqual("".join(chunks), TEXT)

    def test_offset_at_end_returns_empty_not_error(self):
        out = note_window(TEXT, {"offset": len(TEXT)}, DEFAULT)
        self.assertEqual(out["content"], "")
        self.assertFalse(out["truncated"])
        self.assertIsNone(out["next_offset"])

    def test_offset_beyond_total_is_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            note_window(TEXT, {"offset": len(TEXT) + 1}, DEFAULT)
        self.assertIn("超出正文长度", str(ctx.exception))

    def test_negative_offset_is_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            note_window(TEXT, {"offset": -1}, DEFAULT)
        self.assertIn("不能为负数", str(ctx.exception))

    def test_zero_limit_is_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            note_window(TEXT, {"limit": 0}, DEFAULT)
        self.assertIn("必须是正整数", str(ctx.exception))

    def test_oversized_limit_is_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            note_window(TEXT, {"limit": MAX_NOTE_READ + 1}, DEFAULT)
        self.assertIn(f"最多 {MAX_NOTE_READ} 字", str(ctx.exception))

    def test_non_integer_limit_is_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            note_window(TEXT, {"limit": "abc"}, DEFAULT)
        self.assertIn("必须是整数", str(ctx.exception))


class TestToolGetNote(unittest.TestCase):
    def test_default_result_shape_and_content(self):
        out = _tools("短文").tool_get_note({"id": 1}, None)
        self.assertEqual(out["content"], "短文")
        self.assertEqual(out["content_len"], 2)
        self.assertFalse(out["truncated"])
        self.assertIsNone(out["next_offset"])

    def test_long_note_reads_range_through_tool(self):
        out = _tools(TEXT).tool_get_note({"id": 1, "offset": 200000, "limit": 6000}, None)
        self.assertEqual(out["content"], TEXT[200000:206000])
        self.assertEqual(out["content_len"], len(TEXT))
        self.assertEqual(out["next_offset"], 206000)

    def test_bad_boundary_becomes_readable_error(self):
        with self.assertRaises(AppError) as ctx:
            _tools(TEXT).tool_get_note({"id": 1, "offset": len(TEXT) + 1}, None)
        self.assertIn("超出正文长度", ctx.exception.message)

    def test_zero_attachments_keeps_old_shape(self):
        out = _tools("短文").tool_get_note({"id": 1}, None)
        self.assertEqual(out, {
            "id": 1, "name": "长文", "type": "note", "path": "", "tags": [],
            "content_len": 2, "child_count": 0, "attachment_count": 0,
            "ref_count": 0, "refs": [], "ref_more": 0, "ref_dangling": 0,
            "locked": False,
            "offset": 0, "limit": 2, "content": "短文", "truncated": False,
            "next_offset": None, "links": [], "links_total": 0,
            "links_truncated": False})

    def test_five_attachments_listed_in_storage_order(self):
        entries = [{"id": f"a{i}", "node_id": 1, "original_name": n}
                   for i, n in enumerate(("zeta.png", "alpha.png", "b.png", "c.png", "d.png"))]
        out = _tools("正文", entries).tool_get_note({"id": 1}, None)
        self.assertEqual(out["attachment_names"],
                         ["zeta.png", "alpha.png", "b.png", "c.png", "d.png"])
        self.assertNotIn("attachment_names_omitted", out)

    def test_more_than_five_reports_count_without_sixth_name(self):
        entries = [{"id": f"a{i}", "node_id": 1, "original_name": f"图{i}.jpg"}
                   for i in range(6)]
        out = _tools("正文", entries).tool_get_note({"id": 1}, None)
        self.assertEqual(out["attachment_names"], [f"图{i}.jpg" for i in range(5)])
        self.assertEqual(out["attachment_names_omitted"], 1)
        self.assertNotIn("图5.jpg", out["attachment_names"])

    def test_source_ref_is_not_listed_as_name(self):
        entries = [{"id": "x", "node_id": 2, "source_node_id": 1,
                    "original_name": "借用.png"}]
        out = _tools("正文", entries).tool_get_note({"id": 1}, None)
        self.assertNotIn("attachment_names", out)

    def test_long_names_clipped_and_6000_char_result_not_clipped(self):
        entries = [{"id": f"a{i}", "node_id": 1, "original_name": "长" * 300 + ".png"}
                   for i in range(5)]
        out = _tools(TEXT[:6000], entries).tool_get_note({"id": 1, "limit": 6000}, None)
        self.assertTrue(all(len(n) == 60 for n in out["attachment_names"]))
        text = clip(out, CONFIG["ai_tool_result_chars"])
        self.assertLessEqual(len(text), CONFIG["ai_tool_result_chars"])
        self.assertEqual(json.loads(text)["attachment_names"],
                         out["attachment_names"])       # 没被包成 preview

    def test_clip_stays_within_limit_when_preview_needs_escaping(self):
        text = clip(["xxxxx"] * 2000, CONFIG["ai_tool_result_chars"])
        self.assertLessEqual(len(text), CONFIG["ai_tool_result_chars"])
        self.assertTrue(json.loads(text)["truncated"])


if __name__ == "__main__":
    unittest.main()
