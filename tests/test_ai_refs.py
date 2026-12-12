"""园丁读引用：引用节点作为虚拟子节点、正文链接随 get_note 带出。"""

import json
import unittest
from types import SimpleNamespace

from app.config import CONFIG
from app.core import node_query as nq
from app.core.ai_tools import fit_note
from app.services.gardener_tools import GardenerTools


def _node(i, name, parent=None, refs=(), encrypted=False):
    return SimpleNamespace(id=i, name=name, type="note", parent_id=parent,
                           referenced_node_ids=list(refs), order=0,
                           is_starred=False, is_encrypted=encrypted, tags=[])


class _Nodes:
    def __init__(self, nodes):
        self._nodes = nodes

    def all(self):
        return self._nodes


class _Contents:
    def __init__(self, texts):
        self._texts = texts

    def all_texts(self):
        return self._texts


class _Attachments:
    def count_map(self):
        return {}

    def entries(self):
        return []


class _NodeService:
    """get_detail 的 node 部分刻意不带 referenced_node_ids，贴近真实 brief。"""

    def __init__(self, nodes, texts=None, locked=False):
        self.nodes = _Nodes(nodes)
        self.contents = _Contents(texts or {})
        self.texts = texts or {}
        self.locked = locked

    def get_detail(self, node_id):
        node = next(n for n in self.nodes.all() if n.id == node_id)
        return {"node": {"name": node.name, "type": node.type, "tags": [],
                         "is_encrypted": node.is_encrypted},
                "path": [], "content": self.texts.get(node_id, ""),
                "locked": self.locked}


class _Reference:
    def __init__(self, items=()):
        self.items = list(items)
        self.calls = 0

    def outlinks(self, node_id):
        self.calls += 1
        return {"items": self.items}


def _tools(nodes, texts=None, items=(), locked=False):
    return GardenerTools({"node": _NodeService(nodes, texts, locked),
                          "search": None, "tag": None,
                          "attachments": _Attachments(),
                          "reference": _Reference(items)})


def _tree():
    """P(1) → C(2)，C 引用 R(3)，R 另有真实子节点 S(5)，C 还有真子节点 G(4)。"""
    return [_node(1, "P"), _node(2, "C", 1, refs=[3]),
            _node(3, "R"), _node(4, "G", 2, refs=[6]),
            _node(5, "S", 3), _node(6, "X")]


class TestVirtualRefRows(unittest.TestCase):
    def test_ref_appears_as_child_of_referrer(self):
        rows = _tools(_tree()).tool_list_tree({"parent_id": 1, "depth": 2}, None)["items"]
        by_id = {row["id"]: row for row in rows}
        ref = by_id[3]
        self.assertEqual(ref["via"], "ref")
        self.assertEqual(ref["parent_id"], 2)
        self.assertEqual(ref["level"], 1)
        self.assertEqual(ref["path"], "P / C / R")
        self.assertNotIn("via", by_id[4])

    def test_ref_target_subtree_is_not_expanded(self):
        rows = _tools(_tree()).tool_list_tree({"parent_id": 1, "depth": 2}, None)["items"]
        self.assertNotIn(5, [row["id"] for row in rows])

    def test_deepest_row_keeps_ref_preview(self):
        rows = _tools(_tree()).tool_list_tree({"parent_id": 1, "depth": 1}, None)["items"]
        by_id = {row["id"]: row for row in rows}
        self.assertNotIn(6, by_id)
        self.assertEqual(by_id[4]["refs"], [{"id": 6, "name": "X"}])
        self.assertEqual(by_id[2]["refs"], [{"id": 3, "name": "R"}])

    def test_self_ref_is_not_a_row_or_preview(self):
        nodes = [_node(1, "P"), _node(2, "C", 1, refs=[2, 3]), _node(3, "R")]
        rows = _tools(nodes).tool_list_tree({"parent_id": 1, "depth": 2}, None)["items"]
        self.assertEqual([row["id"] for row in rows], [2, 3])
        self.assertEqual(rows[0]["refs"], [{"id": 3, "name": "R"}])
        self.assertEqual(rows[0]["ref_more"], 0)
        self.assertEqual(rows[0]["ref_dangling"], 1)

    def test_queried_node_own_refs_are_children(self):
        nodes = [_node(1, "P", refs=[7]), _node(7, "X")]
        rows = _tools(nodes).tool_list_tree({"parent_id": 1}, None)["items"]
        self.assertEqual([row["id"] for row in rows], [7])
        self.assertEqual(rows[0]["via"], "ref")
        self.assertEqual(rows[0]["parent_id"], 1)
        self.assertEqual(rows[0]["path"], "P / X")

    def test_dangling_ref_is_counted_not_rendered(self):
        nodes = [_node(1, "P"), _node(2, "C", 1, refs=[99])]
        rows = _tools(nodes).tool_list_tree({"parent_id": 1, "depth": 2}, None)["items"]
        self.assertEqual([row["id"] for row in rows], [2])
        self.assertEqual(rows[0]["ref_count"], 1)
        self.assertEqual(rows[0]["refs"], [])
        self.assertEqual(rows[0]["ref_more"], 0)
        self.assertEqual(rows[0]["ref_dangling"], 1)

    def test_descendants_include_virtual_ref_row(self):
        rows = nq.descendants(_tree(), {}, {}, 1, None)
        by_id = {row["id"]: row for row in rows}
        self.assertEqual(by_id[3]["via"], "ref")
        self.assertEqual(by_id[3]["parent_id"], 2)
        self.assertEqual(by_id[3]["depth"], 2)
        self.assertEqual(by_id[3]["path"], "P / C / R")
        self.assertEqual(by_id[4]["depth"], 2)
        self.assertNotIn(5, by_id)

    def test_descendants_hide_ref_outside_scope(self):
        rows = nq.descendants(_tree(), {}, {}, 1, {1, 2, 4})
        self.assertEqual(sorted(row["id"] for row in rows), [2, 4])


class TestGetNoteLinksAndRefs(unittest.TestCase):
    def test_body_links_only_keep_link_via(self):
        items = [
            {"text": "甲", "via": "link", "state": "ok", "ids": [5], "snippet": "…"},
            {"text": "乙", "via": "link", "state": "ambiguous", "ids": [6, 7]},
            {"text": "丙", "via": "link", "state": "dangling", "ids": []},
            {"text": "丁", "via": "ref", "state": "ok", "ids": [8]},
        ]
        out = _tools([_node(1, "长文")], {1: "正文"}, items).tool_get_note({"id": 1}, None)
        self.assertEqual(out["links"], [
            {"name": "甲", "state": "ok", "ids": [5]},
            {"name": "乙", "state": "ambiguous", "ids": [6, 7]},
            {"name": "丙", "state": "dangling", "ids": []}])
        self.assertEqual(out["links_total"], 3)
        self.assertFalse(out["links_truncated"])

    def test_links_truncated_at_preview_limit(self):
        items = [{"text": f"n{i}", "via": "link", "state": "ok", "ids": [i]}
                 for i in range(21)]
        out = _tools([_node(1, "长文")], {1: ""}, items).tool_get_note({"id": 1}, None)
        self.assertEqual(len(out["links"]), 20)
        self.assertEqual(out["links_total"], 21)
        self.assertTrue(out["links_truncated"])

    def test_locked_note_skips_link_parsing(self):
        tools = _tools([_node(1, "加密")], {1: ""}, locked=True)
        out = tools.tool_get_note({"id": 1}, None)
        self.assertEqual(out["links"], [])
        self.assertTrue(out["links_locked"])
        self.assertEqual(tools.reference.calls, 0)

    def test_refs_come_from_full_node_not_detail_brief(self):
        nodes = [_node(1, "持有者", refs=[9]), _node(9, "目标")]
        out = _tools(nodes, {1: ""}).tool_get_note({"id": 1}, None)
        self.assertEqual(out["ref_count"], 1)
        self.assertEqual(out["refs"], [{"id": 9, "name": "目标"}])
        self.assertEqual(out["ref_more"], 0)
        self.assertEqual(out["ref_dangling"], 0)

    def test_missing_ref_target_counts_as_dangling(self):
        nodes = [_node(1, "持有者", refs=[99])]
        out = _tools(nodes, {1: ""}).tool_get_note({"id": 1}, None)
        self.assertEqual(out["ref_count"], 1)
        self.assertEqual(out["refs"], [])
        self.assertEqual(out["ref_more"], 0)
        self.assertEqual(out["ref_dangling"], 1)


class TestNoteBudget(unittest.TestCase):
    LIMIT = CONFIG["ai_tool_result_chars"]

    def test_links_trimmed_first_then_reported(self):
        ref_ids = list(range(10, 20))
        nodes = [_node(1, "长文", refs=ref_ids)]
        nodes += [_node(i, "引用目标" * 8) for i in ref_ids]
        items = [{"text": "链接名字" * 12, "via": "link", "state": "ok", "ids": [i]}
                 for i in range(21)]
        out = _tools(nodes, {1: "正" * 6000}, items).tool_get_note(
            {"id": 1, "limit": 6000}, None)
        self.assertLessEqual(len(json.dumps(out, ensure_ascii=False)), self.LIMIT)
        self.assertIn("links", out["trimmed"])
        self.assertTrue(out["links_truncated"])
        self.assertEqual(out["links_total"], 21)
        self.assertEqual(out["ref_count"], 10)
        self.assertEqual(len(out["refs"]) + out["ref_more"] + out["ref_dangling"], 10)

    def test_refs_trimmed_become_ref_more(self):
        ref_ids = list(range(10, 20))
        nodes = [_node(1, "长文", refs=ref_ids)]
        nodes += [_node(i, "目标" * 100) for i in ref_ids]
        out = _tools(nodes, {1: "正" * 6000}).tool_get_note(
            {"id": 1, "limit": 6000}, None)
        self.assertLessEqual(len(json.dumps(out, ensure_ascii=False)), self.LIMIT)
        self.assertIn("refs", out["trimmed"])
        self.assertEqual(out["ref_dangling"], 0)
        self.assertEqual(len(out["refs"]) + out["ref_more"], 10)
        self.assertGreater(out["ref_more"], 0)


class TestNoteWindowBudget(unittest.TestCase):
    def test_content_shrinks_only_after_lists(self):
        result = {"content_len": 6000, "offset": 0, "limit": 6000,
                  "content": "字" * 6000, "truncated": False, "next_offset": None,
                  "links": [], "refs": [], "ref_dangling": 0}
        out = fit_note(result, 1000)
        self.assertLessEqual(len(json.dumps(out, ensure_ascii=False)), 1000)
        self.assertEqual(out["limit"], len(out["content"]))
        self.assertEqual(out["next_offset"], out["limit"])
        self.assertTrue(out["truncated"])
        self.assertIn("content", out["trimmed"])

    def test_leading_trailing_spaces_do_not_shift_offsets(self):
        text = "  " + "甲" * 50 + "  \n"
        out = _tools([_node(1, "长文")], {1: text}).tool_get_note(
            {"id": 1, "offset": 10, "limit": 10}, None)
        self.assertEqual(out["content_len"], 50)
        self.assertEqual(out["content"], "甲" * 10)
        self.assertEqual(out["next_offset"], 20)
        self.assertTrue(out["truncated"])


class _LinksRef:
    def __init__(self, back=(), out=()):
        self._back, self._out = list(back), list(out)

    def backlinks(self, node_id):
        return {"items": self._back}

    def outlinks(self, node_id):
        return {"items": self._out}


def _link_tools(nodes, back=(), out=()):
    return GardenerTools({"node": _NodeService(nodes),
                          "search": None, "tag": None,
                          "attachments": _Attachments(),
                          "reference": _LinksRef(back, out)})


class TestGetLinks(unittest.TestCase):
    """出链条目只有 text / via / state / ids / hints，没有 id / name。"""

    def test_outlinks_use_text_as_name_and_keep_all_ids(self):
        items = [
            {"text": "甲", "via": "link", "state": "ok", "ids": [5], "hints": []},
            {"text": "乙", "via": "link", "state": "ambiguous",
             "ids": [6, 7], "hints": []},
            {"text": "丙", "via": "link", "state": "dangling", "ids": [],
             "hints": ["丙丙"]},
            {"text": "丁", "via": "ref", "state": "ok", "ids": [8], "hints": []},
        ]
        out = _link_tools([_node(1, "长文")], out=items).tool_get_links({"id": 1}, None)
        self.assertEqual(out["outlinks"], [
            {"name": "甲", "via": "link", "state": "ok", "ids": [5], "hints": []},
            {"name": "乙", "via": "link", "state": "ambiguous",
             "ids": [6, 7], "hints": []},
            {"name": "丙", "via": "link", "state": "dangling", "ids": [],
             "hints": ["丙丙"]},
            {"name": "丁", "via": "ref", "state": "ok", "ids": [8], "hints": []}])

    def test_backlinks_keep_id_and_name(self):
        back = [{"id": 2, "name": "引用方", "type": "note", "tags": [],
                 "via": "link", "snippet": "…"}]
        out = _link_tools([_node(1, "长文")], back=back).tool_get_links({"id": 1}, None)
        self.assertEqual(out["backlinks"], [{"id": 2, "name": "引用方"}])


class TestContentLenConsistency(unittest.TestCase):
    def test_whitespace_only_note_is_empty_across_tools(self):
        nodes = [_node(1, "P"), _node(2, "空", 1)]
        tools = _tools(nodes, {2: "\n\n  \t"})
        note = tools.tool_get_note({"id": 2}, None)
        tree_rows = tools.tool_list_tree({"parent_id": 1}, None)["items"]
        found = tools.tool_find_nodes({"empty": True}, None)["items"]
        self.assertEqual(note["content_len"], 0)
        self.assertEqual(tree_rows[0]["content_len"], 0)
        self.assertEqual([row["id"] for row in found], [2])


if __name__ == "__main__":
    unittest.main()
