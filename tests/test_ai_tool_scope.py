# -*- coding: utf-8 -*-
"""①附件分布总数 / ③via / ④范围过滤 / ⑥截断总量：真实仓储 + 临时目录。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

base = sys.argv[1] if len(sys.argv) > 1 else ""
if base:
    sys.path.insert(0, base)

from app.core.gardener_read import paginate, tree_page                     # noqa: E402
from app.data.json_store import atomic_write                              # noqa: E402
from app.data.repository import ContentRepo, GardenStore, NodeRepo         # noqa: E402
from app.services.attachment_service import AttachmentService              # noqa: E402
from app.services.reference_service import ReferenceService                # noqa: E402
from app.services.search_service import SearchService                    # noqa: E402
from app.services.tag_service import TagService                           # noqa: E402
from app.services.gardener_tools import GardenerTools                      # noqa: E402
from app.config import CONFIG                                             # noqa: E402
from app.errors import AppError, INVALID_ARG                             # noqa: E402


def _node(nid, name, parent, type_="note", att=()):
    return {"id": nid, "name": name, "type": type_, "parent_id": parent,
            "attachment_ids": list(att), "referenced_node_ids": [],
            "order": 0, "is_starred": False, "is_encrypted": False, "tags": []}


class _NodeSvc:
    def __init__(self, store):
        self.nodes = NodeRepo(store)
        self.contents = ContentRepo(store)

    def get_detail(self, node_id):
        node = self.nodes.get(node_id)
        return {"node": {"name": node.name, "type": node.type,
                         "tags": list(node.tags),
                         "attachment_ids": list(node.attachment_ids)},
                "path": [], "content": self.contents.get(node_id), "locked": False}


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

    def contents(self, mapping):
        for nid, text in mapping.items():
            self.store.contents[str(nid)] = text

    def entry(self, eid, rel, node_id=None, data=b"x"):
        path = self.att_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.store.raw["attachments"].append(
            {"id": eid, "relative_path": rel,
             "original_name": rel.rsplit("/", 1)[-1], "node_id": node_id})


class TestOverviewTotal(Base):
    def test_total_is_global_and_omitted_nodes_reported(self):
        self.nodes(_node(1, "P", None, "folder"), _node(2, "C", 1))
        self.entry("a0", "p/one.jpg", 1)
        for idx in range(3):
            self.entry(f"a{idx + 1}", f"c/c{idx}.jpg", 2)
        self.entry("free", "loose.jpg")                    # 游离
        out = self.tools.tool_attachment_overview({"max_per_node": 2}, None)
        self.assertEqual(out["total_attachments"], 5)
        self.assertEqual(out["nodes_over_limit"], 1)
        self.assertEqual(out["matched_nodes"], 1)


class TestAttachmentNamesMatchCount(Base):
    def test_ref_type_attachment_is_named_with_the_same_set(self):
        self.nodes(_node(1, "P", None, "folder", att=["r1"]),
                   _node(2, "C", 1, att=["r2", "r3"]))
        self.entry("r1", "c/borrowed.jpg", 2)
        self.entry("r2", "c/own2.jpg", 2)
        self.entry("r3", "c/own3.jpg", 2)
        out = self.tools.tool_get_note({"id": 1}, None)
        self.assertEqual(out["attachment_count"], 1)
        self.assertEqual(out["attachment_names"], ["borrowed.jpg"])
        self.assertNotIn("attachment_names_omitted", out)

    def test_total_equals_names_plus_omitted(self):
        self.nodes(_node(1, "P", None, "folder", att=["r1"]))
        for idx in range(6):
            self.entry(f"a{idx}", f"p/{idx}.jpg", 1)
        self.entry("r1", "c/borrowed.jpg", 2)
        out = self.tools.tool_get_note({"id": 1}, None)
        self.assertEqual(out["attachment_count"],
                         len(out["attachment_names"]) + out["attachment_names_omitted"])
        self.assertEqual(out["attachment_count"], 7)
        self.assertEqual(len(out["attachment_names"]), 5)
        self.assertEqual(out["attachment_names_omitted"], 2)


class TestRecursiveVia(Base):
    def test_child_owned_is_owner_and_outside_ref_is_ref(self):
        self.nodes(_node(1, "P", None, "folder", att=["r1"]),
                   _node(2, "C", 1), _node(3, "X", None))
        self.entry("own", "c/own.jpg", 2)
        self.entry("r1", "x/borrow.jpg", 3)
        rows = {r["id"]: r["via"]
                for r in self.tools.tool_list_attachments({"node_id": 1}, None)["items"]}
        self.assertEqual(rows, {"own": "owner", "r1": "ref"})


class TestRefTargets(Base):
    def _row(self, allowed=None):
        out = self.tools.tool_list_attachments({"node_id": 1}, allowed)
        return {r["id"]: r for r in out["items"]}["r1"]

    def _tree(self):
        self.nodes(_node(1, "P", None, "folder", att=["r1"]),
                   _node(2, "C", 1, att=["r1"]),
                   _node(3, "X", None, att=["r1"]))
        self.entry("r1", "p/borrow.jpg", 1)

    def test_rows_show_other_referencing_nodes(self):
        self._tree()
        row = self._row()
        self.assertEqual(row["ref_node_ids"], [2, 3])
        self.assertEqual(row["ref_count"], 2)

    def test_ref_targets_stay_inside_scope(self):
        self._tree()
        self.assertEqual(self._row({1, 2})["ref_node_ids"], [2])

    def test_owner_only_attachment_has_no_ref_fields(self):
        self.nodes(_node(1, "P", None, "folder", att=["r1"]))
        self.entry("r1", "p/own.jpg", 1)
        self.assertNotIn("ref_node_ids", self._row())


class _FakeRef:
    def backlinks(self, node_id):
        return {"items": [{"id": 1, "name": "在范围"}, {"id": 3, "name": "范围外"}]}

    def outlinks(self, node_id):
        return {"items": [{"text": "外部名", "via": "link", "state": "dangling",
                           "ids": [3], "hints": ["外部近名"]}]}


class _ManyRef:
    def backlinks(self, node_id):
        return {"items": [{"id": 100 + i, "name": f"B{i}"} for i in range(30)]}

    def outlinks(self, node_id):
        return {"items": [{"text": f"O{i}", "via": "link", "state": "ok",
                           "ids": [100 + i], "hints": []} for i in range(30)]}


class TestScopeFiltering(Base):
    def test_list_attachments_drops_out_of_scope_owner(self):
        self.nodes(_node(1, "P", None, "folder", att=["r1"]), _node(3, "X", None))
        self.entry("a1", "p/a.jpg", 1)
        self.entry("out", "x/out.jpg", 3)
        self.entry("r1", "x/borrow.jpg", 3)
        out = self.tools.tool_list_attachments({"node_id": None}, {1})
        self.assertEqual([r["id"] for r in out["items"]], ["a1", "r1"])

    def test_duplicates_only_pair_inside_scope(self):
        self.nodes(_node(1, "P", None, "folder"), _node(3, "X", None))
        self.entry("a1", "p/same.jpg", 1, data=b"1234")
        self.entry("a2", "p/sub/same.jpg", 1, data=b"1234")
        self.entry("out", "x/same.jpg", 3, data=b"1234")
        self.assertEqual(self.tools.tool_find_duplicates({}, None)["groups"][0]["count"], 3)
        scoped = self.tools.tool_find_duplicates({}, {1})
        self.assertEqual(scoped["groups"][0]["count"], 2)
        self.assertEqual(scoped["scanned_files"], 2)

    def test_get_links_hides_out_of_scope_names_and_hints(self):
        self.nodes(_node(1, "P", None, "folder"))
        self.tools.reference = _FakeRef()
        out = self.tools.tool_get_links({"id": 1}, {1})
        self.assertEqual(out["backlinks"], [{"id": 1, "name": "在范围"}])
        self.assertEqual(out["outlinks"][0]["ids"], [])
        self.assertEqual(out["outlinks"][0]["hints"], [])


class TestLinkHealthSingleScan(Base):
    def test_health_and_dangling_share_one_scan(self):
        self.nodes(_node(1, "P", None))
        self.contents({1: "[[不存在]]"})
        from unittest import mock
        from app.services import reference_service as rs
        with mock.patch.object(rs, "scan_links", wraps=rs.scan_links) as spy:
            out = self.tools.tool_link_health({"dangling_limit": 5}, None)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(out["dangling_total"], 1)


    def test_health_returns_top_linked_and_referenced(self):
        self.nodes(_node(1, "P", None), _node(2, "B", None))
        self.contents({1: "[[B]]"})
        out = self.tools.tool_link_health({}, None)
        self.assertEqual(out["top_linked"], [{"id": 2, "name": "B", "count": 1}])
        self.assertEqual(out["referenced"], 0)

    def test_find_nodes_rejects_bad_range(self):
        self.nodes(_node(1, "P", None))
        with self.assertRaises(AppError) as ctx:
            self.tools.tool_find_nodes({"content_min": "abc"}, None)
        self.assertEqual(ctx.exception.code, INVALID_ARG)
        self.assertIn("content_min", ctx.exception.message)

    def test_find_nodes_accepts_numeric_strings(self):
        self.nodes(_node(1, "P", None))
        out = self.tools.tool_find_nodes(
            {"content_min": "0", "content_max": "3"}, None)
        self.assertEqual(out["total"], 1)


class TestTruncationTotals(Base):
    def test_list_tree_pages_over_rows(self):
        self.nodes(_node(1, "P", None, "folder"))
        self.nodes(*[_node(1000 + i, f"N{i}", 1) for i in range(30)])
        out = self.tools.tool_list_tree({"parent_id": 1, "depth": 1}, None)
        self.assertEqual(out["total_rows"], 30)
        self.assertEqual(out["available_rows"], 30)
        self.assertEqual(len(out["items"]), 25)
        self.assertEqual(out["omitted"], 5)
        self.assertTrue(out["has_more"])
        self.assertEqual(out["next_offset"], 25)
        page = self.tools.tool_list_tree(
            {"parent_id": 1, "depth": 1, "offset": 25}, None)
        self.assertEqual(len(page["items"]), 5)
        self.assertFalse(page["has_more"])
        self.assertIsNone(page["next_offset"])

    def test_list_tree_total_counts_depth_cut_rows(self):
        self.nodes(_node(1, "P", None, "folder"))
        self.nodes(_node(2, "C", 1), _node(3, "G", 2))
        out = self.tools.tool_list_tree({"parent_id": 1}, None)
        self.assertEqual([row["id"] for row in out["items"]], [2])
        self.assertEqual(out["total_rows"], 2)
        self.assertEqual(out["available_rows"], 1)
        self.assertEqual(out["deeper_rows"], 1)
        self.assertTrue(out["truncated"])

    def test_list_tree_rejects_parent_outside_scope(self):
        self.nodes(_node(1, "P", None, "folder"))
        self.nodes(_node(2, "C", 1), _node(3, "X", None))
        with self.assertRaises(AppError):
            self.tools.tool_list_tree({"parent_id": 3}, {1, 2})

    def test_list_tree_page_stays_within_result_limit(self):
        self.nodes(_node(1, "P", None, "folder"))
        self.nodes(*[_node(1000 + i, "长" * 300, 1) for i in range(25)])
        out = self.tools.tool_list_tree({"parent_id": 1, "depth": 1}, None)
        self.assertLessEqual(len(json.dumps(out, ensure_ascii=False)),
                             CONFIG["ai_tool_result_chars"])
        self.assertLess(out["returned"], 25)
        self.assertTrue(out["has_more"])
        self.assertEqual(out["next_offset"], out["returned"])

    def test_get_links_reports_side_totals(self):
        self.nodes(_node(1, "P", None, "folder"))
        self.tools.reference = _ManyRef()
        out = self.tools.tool_get_links({"id": 1}, None)
        self.assertEqual(out["backlinks_total"], 30)
        self.assertEqual(len(out["backlinks"]), 25)
        self.assertEqual(out["outlinks_total"], 30)
        self.assertEqual(len(out["outlinks"]), 25)

    def test_get_links_pages_by_side(self):
        self.nodes(_node(1, "P", None, "folder"))
        self.tools.reference = _ManyRef()
        out = self.tools.tool_get_links({"id": 1}, None)
        self.assertEqual(out["backlinks_offset"], 0)
        self.assertEqual(out["backlinks_limit"], 25)
        self.assertTrue(out["backlinks_has_more"])
        self.assertEqual(out["backlinks_next_offset"], 25)
        self.assertTrue(out["outlinks_has_more"])
        self.assertEqual(out["outlinks_next_offset"], 25)
        page = self.tools.tool_get_links(
            {"id": 1, "backlinks_offset": 25, "backlinks_limit": 10}, None)
        self.assertEqual([r["name"] for r in page["backlinks"]],
                         [f"B{i}" for i in range(25, 30)])
        self.assertFalse(page["backlinks_has_more"])
        self.assertIsNone(page["backlinks_next_offset"])


class TestSearchAndTagMetrics(Base):
    def _enable_search_and_tags(self):
        self.tools.search = SearchService(self.tools.node_service.nodes,
                                          self.tools.node_service.contents)
        self.tools.tag = TagService(self.tools.node_service.nodes)

    def test_search_rows_carry_metrics(self):
        self.nodes(_node(1, "目标", None), _node(2, "子", 1))
        self.contents({1: "关键词正文", 2: "  "})
        self._enable_search_and_tags()
        row = self.tools.tool_search({"q": "关键词"}, None)["items"][0]
        self.assertEqual(row["content_len"], 5)
        self.assertEqual(row["child_count"], 1)
        self.assertEqual(row["ref_count"], 0)
        self.assertEqual(row["attachment_count"], 0)

    def test_rows_carry_tags(self):
        node = _node(1, "带标签", None)
        node["tags"] = ["情绪", "主题/示例主题"] + [f"标签{i:02d}" for i in range(10)]
        self.nodes(node)
        self.contents({1: "关键词正文"})
        self._enable_search_and_tags()
        row = self.tools.tool_search({"q": "关键词"}, None)["items"][0]
        self.assertEqual(row["tags"][:2], ["情绪", "主题/示例主题"])
        self.assertEqual(len(row["tags"]), 8)
        self.assertEqual(row["tag_more"], 4)

    def test_find_by_tag_rows_carry_metrics(self):
        root, child = _node(1, "空节点", None), _node(2, "子", 1)
        root["tags"], child["tags"] = ["情绪"], ["情绪"]
        self.nodes(root, child)
        self._enable_search_and_tags()
        rows = {r["id"]: r for r in self.tools.tool_find_by_tag(
            {"tags": ["情绪"]}, None)["items"]}
        self.assertEqual(rows[1]["content_len"], 0)
        self.assertEqual(rows[1]["child_count"], 1)
        self.assertEqual(rows[2]["child_count"], 0)

    def test_find_by_tag_trims_rows_to_budget(self):
        rows = []
        for i in range(25):
            node = _node(i + 1, f"节点{i}" + "长" * 300, None)
            node["tags"] = ["批量"]
            rows.append(node)
        self.nodes(*rows)
        self._enable_search_and_tags()
        out = self.tools.tool_find_by_tag({"tags": ["批量"]}, None)
        self.assertLessEqual(len(json.dumps(out, ensure_ascii=False)),
                             CONFIG["ai_tool_result_chars"])
        self.assertGreater(out["dropped"], 0)
        self.assertEqual(out["limit"], 25)
        self.assertEqual(out["returned"], len(out["items"]))
        self.assertEqual(out["returned"] + out["dropped"], 25)
        self.assertTrue(out["has_more"])
        self.assertEqual(out["next_offset"], out["returned"])


class TestBadNumericArgs(Base):
    """模型写错分页参数时，要给具体字段名，而不是甩英文异常或「执行出错」。"""

    def test_paginate_names_the_bad_field(self):
        for field in ("limit", "offset"):
            with self.assertRaises(ValueError) as ctx:
                paginate([1, 2], {field: "abc"}, 10, 25)
            self.assertIn(field, str(ctx.exception))
            self.assertIn("整数", str(ctx.exception))

    def test_tree_page_names_the_bad_field(self):
        ctx = {"rows": [], "available": 0, "full": 0,
               "parent": None, "depth": 0}
        with self.assertRaises(ValueError) as caught:
            tree_page({"offset": "abc"}, ctx, 8000)
        self.assertIn("offset", str(caught.exception))

    def test_run_wraps_value_error_as_invalid_arg(self):
        self.nodes(_node(1, "P", None))
        self.contents({1: "abc"})
        with self.assertRaises(AppError) as caught:
            self.tools.run("get_note", {"id": 1, "offset": "abc"}, None)
        self.assertEqual(caught.exception.code, INVALID_ARG)
        self.assertIn("整数", caught.exception.message)

    def test_run_tolerates_none_args(self):
        out = self.tools.run("list_tree", None, None)
        self.assertIsNone(out["parent_id"])
        self.assertEqual(out["items"], [])


if __name__ == "__main__":
    unittest.main()
