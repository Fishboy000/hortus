"""检索增强：字面 / 大小写开关与标签子树排除。

默认值必须与旧行为完全等价（忽略大小写、字面子串）；正则未实现，
传 literal=False 必须被明确拒绝，不能静默降级。
"""

from __future__ import annotations

import unittest

from app.core.ai_tools import PLAN_SPEC, READ_SPECS
from app.core.models import Node
from app.errors import INVALID_ARG, AppError
from app.services.search_service import SearchService, make_snippet
from app.services.tag_service import TagService


class FakeNodes:
    def __init__(self, nodes: list):
        self.nodes = nodes

    def all(self) -> list:
        return self.nodes


class FakeContents:
    def __init__(self, texts: dict):
        self.texts = texts

    def all_texts(self) -> dict:
        return self.texts


class FakeAttachments:
    def __init__(self, entries: list):
        self.entries_list = entries

    def entries(self) -> list:
        return self.entries_list


def make_search(nodes: list, texts: dict, attachments=None) -> SearchService:
    return SearchService(FakeNodes(nodes), FakeContents(texts), attachments)


NODES = [Node(id=1, name="Alpha", type="note"),
         Node(id=2, name="alpha", type="note")]


class TestSearchModes(unittest.TestCase):
    def test_default_is_case_insensitive_substring(self):
        hits = make_search(NODES, {1: "Alpha 正文", 2: "alpha beta"}).query("ALPHA")
        self.assertEqual([h["id"] for h in hits], [1, 2])

    def test_case_sensitive_upper_only(self):
        hits = make_search(NODES, {1: "Alpha 正文", 2: "alpha beta"}).query(
            "Alpha", case_sensitive=True)
        self.assertEqual([h["id"] for h in hits], [1])

    def test_case_sensitive_lower_only(self):
        hits = make_search(NODES, {1: "Alpha 正文", 2: "alpha beta"}).query(
            "alpha", case_sensitive=True)
        self.assertEqual([h["id"] for h in hits], [2])

    def test_literal_false_is_refused(self):
        with self.assertRaises(AppError) as raised:
            make_search(NODES, {}).query("Alpha", literal=False)
        self.assertEqual(raised.exception.code, INVALID_ARG)
        self.assertIn("正则", raised.exception.message)

    def test_empty_keyword_returns_empty(self):
        self.assertEqual(make_search(NODES, {}).query("   "), [])


class TestPathSearch(unittest.TestCase):
    """含 `/` 的词走路径模式；不带斜杠的词必须和旧行为完全等价。"""

    TREE = [Node(id=1, name="示例归档", type="folder"),
            Node(id=2, name="示例经历", type="folder", parent_id=1),
            Node(id=3, name="阶段约定", type="note", parent_id=2)]

    def test_plain_keyword_never_enters_path_mode(self):
        hits = make_search(NODES, {1: "Alpha 正文"}).query("ALPHA")
        self.assertEqual([h["id"] for h in hits], [1, 2])
        self.assertTrue(all(h["matched_in"] in ("name", "content") for h in hits))

    def test_node_path_hit_locates_to_node(self):
        hits = make_search(self.TREE, {}).query("示例归档/示例经历")
        self.assertEqual(hits[0]["id"], 2)
        self.assertEqual(hits[0]["matched_in"], "path")
        self.assertEqual(hits[0]["path"], "示例归档 / 示例经历")

    def test_slash_with_spaces_is_normalized(self):
        a = make_search(self.TREE, {}).query("示例归档/示例经历")
        b = make_search(self.TREE, {}).query("示例归档 / 示例经历")
        self.assertEqual([h["id"] for h in a], [h["id"] for h in b])

    def test_fullwidth_parentheses_in_path(self):
        tree = [Node(id=1, name="草稿箱", type="folder"),
                Node(id=2, name="今天的点（待整理）", type="note", parent_id=1)]
        hits = make_search(tree, {}).query("草稿箱 / 今天的点（待整理）")
        self.assertEqual([h["id"] for h in hits], [2])
        self.assertEqual(hits[0]["matched_in"], "path")

    def test_attachment_hit_locates_to_owner_node(self):
        entries = [{"id": "att_x", "original_name": "一.mp4",
                    "relative_path": "示例归档/示例经历/一.mp4",
                    "source_node_id": 3}]
        svc = make_search(self.TREE, {}, FakeAttachments(entries))
        hits = svc.query("示例归档/示例经历/一.mp4")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["id"], 3)
        self.assertEqual(hits[0]["matched_in"], "attachment")
        self.assertEqual(hits[0]["att_name"], "一.mp4")

    def test_attachment_without_owner_is_skipped(self):
        entries = [{"id": "att_orphan", "original_name": "临时.zip",
                    "relative_path": "示例归档/示例经历/临时.zip"}]
        svc = make_search(self.TREE, {}, FakeAttachments(entries))
        self.assertEqual(svc.query("示例归档/示例经历/临时.zip"), [])

    def test_dedup_keeps_one_hit_per_node(self):
        entries = [{"id": f"att_{i}", "original_name": f"图{i}.jpg",
                    "relative_path": f"示例归档/示例经历/图{i}.jpg",
                    "source_node_id": 2} for i in range(3)]
        svc = make_search(self.TREE, {}, FakeAttachments(entries))
        hits = svc.query("示例经历")
        self.assertEqual(len([h for h in hits if h["id"] == 2]), 1)


class TestSnippetCase(unittest.TestCase):
    def test_ignores_case_by_default(self):
        snippet = make_snippet("HELLO world", "wor", 20)
        self.assertIn("world", snippet)

    def test_case_sensitive_miss_falls_back_to_head(self):
        snippet = make_snippet("HELLO world", "Wor", 20, case_sensitive=True)
        self.assertEqual(snippet, "HELLO world")

    def test_case_sensitive_hit_keeps_original_text(self):
        snippet = make_snippet("HELLO world", "World", 30, case_sensitive=True)
        self.assertIn("world", snippet)


TAG_NODES = [Node(id=1, name="愤怒", type="note", tags=["情绪/负面/愤怒"]),
             Node(id=2, name="开心", type="note", tags=["情绪/正面"]),
             Node(id=3, name="难过", type="note", tags=["情绪/负面"])]


class TestTagExcluded(unittest.TestCase):
    def test_no_exclusion_keeps_old_behavior(self):
        service = TagService(FakeNodes(TAG_NODES))
        self.assertEqual(service.filter_ids(["情绪"]), [1, 2, 3])

    def test_exclusion_is_subtree_negative(self):
        service = TagService(FakeNodes(TAG_NODES))
        self.assertEqual(service.filter_ids(["情绪"], ["情绪/负面"]), [2])

    def test_empty_selection_still_returns_empty(self):
        service = TagService(FakeNodes(TAG_NODES))
        self.assertEqual(service.filter_ids([], ["情绪/负面"]), [])


class TestSpecDeclarations(unittest.TestCase):
    def test_search_notes_declares_modes(self):
        props = READ_SPECS["search_notes"]["parameters"]["properties"]
        self.assertEqual(props["literal"]["type"], "boolean")
        self.assertEqual(props["case_sensitive"]["type"], "boolean")

    def test_find_by_tag_declares_excluded(self):
        props = READ_SPECS["find_by_tag"]["parameters"]["properties"]
        self.assertEqual(props["excluded"]["type"], "array")

    def test_get_links_declares_side_paging(self):
        props = READ_SPECS["get_links"]["parameters"]["properties"]
        for key in ("backlinks_offset", "backlinks_limit",
                    "outlinks_offset", "outlinks_limit"):
            self.assertIn(key, props)

    def test_read_attachment_is_scoped_to_ids_and_opt_in(self):
        """读附件只能按 att id 单条读，且声明里必须写清「按需」——它没有目录级入口。"""
        spec = READ_SPECS["read_attachment"]
        self.assertEqual(spec["parameters"]["required"], ["attachment_id"])
        self.assertIn("att_", spec["parameters"]["properties"]["attachment_id"]["description"])
        for phrase in ("只在任务确需或用户明确要求时读", "不要预读", ".md / .txt"):
            self.assertIn(phrase, spec["description"])


class TestToolGuidance(unittest.TestCase):
    def test_every_declared_tool_has_when_not_to_use(self):
        from app.core.agent import READ_TOOLS, WRITE_TOOLS
        from app.core.tool_guides import TOOL_USAGE
        for name in READ_TOOLS + WRITE_TOOLS:
            self.assertIn(name, TOOL_USAGE, f"{name} 缺少「何时不该用」")

    def test_specs_merge_guidance(self):
        from app.core.agent import profile_of
        from app.core.ai_tools import PLAN_SPEC, READ_SPECS, tool_specs
        for spec in tool_specs(profile_of("gardener")):
            function = spec["function"]
            # 计划类工具都在 PLAN_SPEC（propose_plan / discard_plan），别按名字硬判
            props = PLAN_SPEC if function["name"] in PLAN_SPEC else READ_SPECS
            base = props[function["name"]]["description"]
            self.assertGreater(len(function["description"]), len(base))


if __name__ == "__main__":
    unittest.main()
