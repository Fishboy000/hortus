"""断链偏移定位：保长度遮罩、0 基 offset、1 基 line、代码块外口径。

全部用临时目录建库或纯字符串，不碰真实数据。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core.link_offsets import (code_spans, line_of, link_spans,
                                   literal_starts, locate_dangling, mask_text,
                                   snippet_at)
from app.core.models import Node
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.services.reference_service import ReferenceService


class TestMask(unittest.TestCase):
    def test_masked_text_keeps_length_and_offsets(self):
        text = "前\n```\n[[张三]]\n```\n后"
        masked = mask_text(text)
        self.assertEqual(len(masked), len(text))
        self.assertNotIn("张三", masked)
        self.assertNotIn("```", masked)
        self.assertEqual(masked.count("\n"), text.count("\n"))

    def test_code_spans_cover_fence_and_inline(self):
        text = "正文 `行内` 和\n```\n块\n```"
        spans = code_spans(text)
        self.assertEqual(len(spans), 2)
        self.assertIn("行内", text[spans[0][0]:spans[0][1]])

    def test_literal_starts_ignore_code(self):
        text = "`甲`\n正文也有甲"
        self.assertEqual(literal_starts(text, "甲"), [8])


class TestLinkSpans(unittest.TestCase):
    def test_offsets_are_zero_based_and_code_excluded(self):
        text = "第一行 [[张三]]\n```\n[[示例]]\n```\n第三行 [[张三]]"
        spans = link_spans(text)
        self.assertEqual([(s, e, t) for s, e, t in spans],
                         [(4, 10, "张三"), (30, 36, "张三")])
        self.assertEqual(text[4:10], "[[张三]]")

    def test_inline_code_is_excluded(self):
        text = "用 `[[示例]]` 做语法演示，真链接是 [[老张]]"
        start = text.index("[[老张]]")
        self.assertEqual(link_spans(text), [(start, start + 6, "老张")])

    def test_name_is_stripped_but_span_is_whole(self):
        text = "[[ 老张 ]]"
        start, end, target = link_spans(text)[0]
        self.assertEqual(target, "老张")
        self.assertEqual(text[start:end], "[[ 老张 ]]")

    def test_line_of_is_one_based(self):
        text = "第一行 [[张三]]\n...\n第三行 [[老张]]"
        self.assertEqual(line_of(text, text.index("[[张三]]")), 1)
        self.assertEqual(line_of(text, text.index("[[老张]]")), 3)

    def test_snippet_at_returns_containing_line(self):
        text = "第一行\n第二行是 [[老张]] 的引用\n第三行"
        start = text.index("[[老张]]")
        self.assertIn("[[老张]]", snippet_at(text, start, start + 6))


class BaseDangling(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.garden = root / "garden.json"
        self.contents = root / "node_contents.json"
        atomic_write(self.garden, {"nodes": [], "trash": []})
        atomic_write(self.contents, {})
        self.store = GardenStore(self.garden, self.contents)
        self.store.load()
        self.node_repo = NodeRepo(self.store)
        self.content_repo = ContentRepo(self.store)
        self.ref = ReferenceService(self.node_repo, self.content_repo)

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, nid: int, name: str, body: str = "") -> Node:
        node = Node(id=nid, name=name, type="note")
        self.node_repo.add(node)
        if body:
            self.content_repo.save(nid, body)
        return node


class TestDanglingLocations(BaseDangling):
    BODY = "第一行 [[老张]]\n```\n[[老张]]\n```\n第五行 又见 [[老张]]"

    def test_locations_carry_offset_and_line(self):
        self.add(2, "日记", self.BODY)
        data = self.ref.dangling(limit=10)
        self.assertEqual(data["total"], 1)
        row = data["items"][0]
        self.assertEqual(row["text"], "老张")
        self.assertEqual(len(row["sources"]), 1)      # 旧口径：按节点去重
        self.assertEqual(len(row["locations"]), 2)    # 新口径：逐处明细
        offsets = [loc["offset"] for loc in row["locations"]]
        self.assertEqual(offsets, [4, self.BODY.rfind("[[老张]]")])
        self.assertEqual([loc["line"] for loc in row["locations"]], [1, 5])
        for loc in row["locations"]:
            self.assertEqual(self.BODY[loc["offset"]:loc["offset"] + 6], "[[老张]]")
            self.assertEqual(loc["id"], 2)
            self.assertEqual(loc["name"], "日记")
            self.assertTrue(loc["snippet"])

    def test_code_only_is_not_a_dangling_link(self):
        self.add(2, "日记", "```\n[[老张]]\n```")
        data = self.ref.dangling(limit=10)
        self.assertEqual(data["total"], 0)

    def test_allowed_restricts_sources(self):
        self.add(2, "日记", self.BODY)
        self.add(3, "另一篇", "")
        restricted = self.ref.dangling(limit=10, allowed={3})
        self.assertEqual(restricted["total"], 0)

    def test_truncated_flag(self):
        self.add(2, "日记", "[[甲]] [[乙]] [[丙]]")
        self.add(3, "第二篇", "[[甲]]")
        data = self.ref.dangling(limit=1)
        self.assertTrue(data["truncated"])
        self.assertEqual(len(data["items"]), 1)


class TestLocateDanglingPure(unittest.TestCase):
    def test_multiple_sources(self):
        found = locate_dangling({1: "[[老张]]", 2: "[[老张]]"}, {"老张"}, {1: "甲", 2: "乙"})
        self.assertEqual([loc["id"] for loc in found["老张"]], [1, 2])


if __name__ == "__main__":
    unittest.main()
