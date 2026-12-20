# -*- coding: utf-8 -*-
"""结构视图（`agent_tree`）与路径定位：给外部 agent 认路那一层。

分三段测：
- `app/core/tree.py` 的纯函数：按层取、只列目录、路径解析、重名与断链
- `IngestService.tree`：under / path 的取舍与互斥、depth 缺省
- `IngestApi.tree`：入参映射与信封（拒绝时不落到 service）

断言值都先跑一遍再写死；不碰真实 data/。
"""

from __future__ import annotations

import unittest

from app.api.handlers.ingest import IngestApi
from app.core.models import TYPE_FOLDER, TYPE_NOTE, Node
from app.core.agent_tree import build_view, resolve_path
from app.errors import AppError
from app.services.ingest_service import IngestService, TreeQuery


def _nodes() -> list[Node]:
    """一棵小树：根 → 草稿箱(1)[笔记甲(2), 项目A(3)[笔记乙(4), 子目录(5)]]、归档(6)"""
    return [
        Node(id=1, name="草稿箱", type=TYPE_FOLDER),
        Node(id=2, name="笔记甲", parent_id=1, type=TYPE_NOTE),
        Node(id=3, name="项目A", parent_id=1, type=TYPE_FOLDER),
        Node(id=4, name="笔记乙", parent_id=3, type=TYPE_NOTE),
        Node(id=5, name="子目录", parent_id=3, type=TYPE_FOLDER),
        Node(id=6, name="归档", type=TYPE_FOLDER),
    ]


def _ref_nodes() -> list[Node]:
    """在 _nodes() 上加引用：草稿箱(1) 引用 别处(10) 下的 被引目录(11)，
    11 自己带真实子笔记(12) 并再引用一层 更深一层(13)。"""
    base = _nodes()
    base[0] = Node(id=1, name="草稿箱", type=TYPE_FOLDER, referenced_node_ids=[11])
    return base + [
        Node(id=10, name="别处", type=TYPE_FOLDER),
        Node(id=11, name="被引目录", parent_id=10, type=TYPE_FOLDER,
             referenced_node_ids=[13]),
        Node(id=12, name="被引子笔记", parent_id=11, type=TYPE_NOTE),
        Node(id=13, name="更深一层", type=TYPE_NOTE),
    ]


class TestResolvePath(unittest.TestCase):
    def test_simple_path(self):
        found = resolve_path(_nodes(), "草稿箱/项目A")
        self.assertTrue(found["ok"])
        self.assertEqual(found["node"].id, 3)

    def test_spaces_and_fullwidth_slash(self):
        self.assertEqual(resolve_path(_nodes(), " 草稿箱 ／ 项目A ")["node"].id, 3)

    def test_empty_path_is_root(self):
        found = resolve_path(_nodes(), " / ")
        self.assertTrue(found["ok"])
        self.assertIsNone(found["node"])

    def test_segment_can_be_id(self):
        self.assertEqual(resolve_path(_nodes(), "1/3")["node"].id, 3)

    def test_numeric_name_beats_id_lookup(self):
        """库里真有叫「11」的目录：这一段既是名字也是 id，两边都收。"""
        nodes = _nodes() + [Node(id=9, name="11", parent_id=1, type=TYPE_FOLDER)]
        self.assertEqual(resolve_path(nodes, "草稿箱/11")["node"].id, 9)
        self.assertEqual(resolve_path(nodes, "草稿箱/3")["node"].id, 3)

    def test_trailing_whitespace_name_resolves(self):
        """真实库有名字带尾随换行的节点：显示的路径去空白后仍能定位回自己。"""
        nodes = _nodes() + [Node(id=9, name="流星梦\n", parent_id=1, type=TYPE_FOLDER)]
        self.assertEqual(resolve_path(nodes, "草稿箱/流星梦")["node"].id, 9)
        self.assertEqual(resolve_path(nodes, "草稿箱/流星梦\n")["node"].id, 9)

    def test_missing_segment(self):
        found = resolve_path(_nodes(), "草稿箱/不存在的")
        self.assertFalse(found["ok"])
        self.assertEqual(found["candidates"], [])

    def test_ambiguous_gives_candidates(self):
        nodes = _nodes() + [Node(id=7, name="项目A", parent_id=1, type=TYPE_FOLDER)]
        found = resolve_path(nodes, "草稿箱/项目A")
        self.assertFalse(found["ok"])
        self.assertEqual(sorted(n.id for n in found["candidates"]), [3, 7])


class TestBuildView(unittest.TestCase):
    def test_depth_one_list_level_only(self):
        view = build_view(_nodes(), None, 1, True)
        # 顺序走 sort_key：星标 → order → 名称（按码点，「归」在「草」前）
        self.assertEqual([i["id"] for i in view["items"]], [6, 1])
        self.assertNotIn("children", view["items"][1])
        self.assertTrue(view["items"][1]["has_more"])

    def test_depth_two_nests(self):
        view = build_view(_nodes(), 1, 2, True)
        self.assertEqual([i["id"] for i in view["items"]], [3])
        self.assertEqual([c["id"] for c in view["items"][0]["children"]], [5])
        self.assertNotIn("children", view["items"][0]["children"][0])

    def test_folders_only_counts_notes(self):
        view = build_view(_nodes(), 1, 1, True)
        entry = view["items"][0]
        self.assertEqual(entry["children_count"], 2)
        self.assertEqual(entry["notes_count"], 1)

    def test_all_includes_notes(self):
        view = build_view(_nodes(), 1, 1, False)
        self.assertEqual([i["id"] for i in view["items"]], [2, 3])

    def test_total_counts_descendants(self):
        self.assertEqual(build_view(_nodes(), None, 1, True)["total"], 6)
        self.assertEqual(build_view(_nodes(), 1, 1, True)["total"], 4)
        self.assertEqual(build_view(_nodes(), 5, 1, True)["total"], 0)

    def test_entry_carries_path(self):
        entry = build_view(_nodes(), 1, 1, True)["items"][0]
        self.assertEqual(entry["path"], "草稿箱 / 项目A")

    def test_depth_clamped(self):
        self.assertEqual(build_view(_nodes(), None, 99, True)["depth"], 4)
        self.assertEqual(build_view(_nodes(), None, 0, True)["depth"], 2)   # 0 按缺省算

    def test_parent_entry_null_at_root(self):
        self.assertIsNone(build_view(_nodes(), None, 1, True)["parent"])
        self.assertEqual(build_view(_nodes(), 3, 1, True)["parent"]["name"], "项目A")


class TestReferenceView(unittest.TestCase):
    """引用节点（右键「引用」，referenced_node_ids）= 语义上的子节点。"""

    def test_ref_listed_after_real_children(self):
        view = build_view(_ref_nodes(), 1, 1, False)
        self.assertEqual([i["id"] for i in view["items"]], [2, 3, 11])
        self.assertEqual(view["items"][2]["via"], "ref")
        self.assertNotIn("via", view["items"][0])

    def test_ref_entry_path_and_counts(self):
        entry = build_view(_ref_nodes(), 1, 1, False)["items"][2]
        self.assertEqual(entry["path"], "草稿箱 / 被引目录")
        self.assertEqual(entry["children_count"], 2)      # 真实子项 12 + 引用 13
        self.assertEqual(entry["notes_count"], 2)

    def test_ref_children_nested_with_virtual_paths(self):
        entry = build_view(_ref_nodes(), 1, 2, False)["items"][2]
        kids = entry["children"]
        self.assertEqual([k["id"] for k in kids], [12, 13])
        self.assertEqual(kids[1]["via"], "ref")
        self.assertEqual(kids[0]["path"], "草稿箱 / 被引目录 / 被引子笔记")
        self.assertEqual(kids[1]["path"], "草稿箱 / 被引目录 / 更深一层")

    def test_dedupe_real_child_self_and_dangling(self):
        base = _nodes()
        base[2] = Node(id=3, name="项目A", parent_id=1, type=TYPE_FOLDER,
                       referenced_node_ids=[3, 4, 999, 11])
        nodes = base + [Node(id=11, name="被引目录", type=TYPE_FOLDER)]
        items = build_view(nodes, 1, 1, False)["items"]
        by_id = {i["id"]: i for i in items}
        self.assertEqual([i["id"] for i in items], [2, 3])
        self.assertEqual(by_id[3]["children_count"], 3)   # 4、5 真实 + 11 引用；自引/悬空不算
        view3 = build_view(nodes, 3, 1, False)["items"]
        self.assertEqual([i["id"] for i in view3], [5, 4, 11])   # 真实子项按 sort_key 在前
        self.assertEqual([i["id"] for i in view3 if i.get("via") == "ref"], [11])

    def test_cycle_terminates(self):
        nodes = [Node(id=1, name="甲", type=TYPE_FOLDER, referenced_node_ids=[2]),
                 Node(id=2, name="乙", type=TYPE_FOLDER, referenced_node_ids=[1])]
        view = build_view(nodes, 1, 4, False)
        self.assertEqual(view["items"][0]["id"], 2)
        self.assertNotIn("children", view["items"][0])    # 回到 甲 的那一支掐掉
        self.assertEqual(view["total"], 1)

    def test_cycle_back_not_counted_as_child(self):
        """引用回祖先的那一支不算子项：children_count / has_more 都不能撒谎。"""
        nodes = [Node(id=1, name="甲", type=TYPE_FOLDER, referenced_node_ids=[2]),
                 Node(id=2, name="乙", type=TYPE_FOLDER, referenced_node_ids=[1])]
        entry = build_view(nodes, 1, 4, False)["items"][0]
        self.assertEqual(entry["children_count"], 0)
        self.assertEqual(entry["notes_count"], 0)
        self.assertNotIn("has_more", entry)
        self.assertNotIn("children", entry)

    def test_total_and_folders_only_include_refs(self):
        self.assertEqual(build_view(_ref_nodes(), 1, 1, False)["total"], 7)
        self.assertEqual(build_view(_ref_nodes(), 1, 1, True)["total"], 7)
        items = build_view(_ref_nodes(), 1, 1, True)["items"]
        self.assertEqual([i["id"] for i in items], [3, 11])   # 被引目录是文件夹，留下

    def test_resolve_path_through_ref(self):
        self.assertEqual(resolve_path(_ref_nodes(), "草稿箱/被引目录")["node"].id, 11)
        self.assertEqual(resolve_path(_ref_nodes(), "草稿箱/被引目录/被引子笔记")["node"].id, 12)
        self.assertEqual(resolve_path(_ref_nodes(), "草稿箱/被引目录/更深一层")["node"].id, 13)

    def test_resolve_path_real_and_ref_same_name_gives_candidates(self):
        nodes = _ref_nodes() + [Node(id=14, name="被引目录", parent_id=1, type=TYPE_FOLDER)]
        found = resolve_path(nodes, "草稿箱/被引目录")
        self.assertFalse(found["ok"])
        self.assertEqual(sorted(n.id for n in found["candidates"]), [11, 14])

    def test_duplicate_reference_ids_counted_once(self):
        base = _nodes()
        base[0] = Node(id=1, name="草稿箱", type=TYPE_FOLDER, referenced_node_ids=[11, 11])
        nodes = base + [Node(id=11, name="被引目录", type=TYPE_FOLDER)]
        view = build_view(nodes, 1, 1, True)
        self.assertEqual([i["id"] for i in view["items"]], [3, 11])
        self.assertEqual(view["total"], 5)                 # 真实 2/3/4/5 + 引用 11

    def test_depth_one_cut_when_only_ref_child(self):
        nodes = [Node(id=1, name="甲", type=TYPE_FOLDER, referenced_node_ids=[2]),
                 Node(id=2, name="乙", type=TYPE_FOLDER),
                 Node(id=3, name="丙", type=TYPE_NOTE, parent_id=2)]
        view = build_view(nodes, 1, 1, True)
        self.assertTrue(view["items"][0]["has_more"])
        self.assertTrue(view["cut"])
        self.assertEqual(view["items"][0]["children_count"], 1)
        self.assertEqual(view["total"], 2)


class _FakeNodes:
    """只实现 IngestService.tree 用到的那两个方法，记录收到的入参。"""

    def __init__(self):
        self.seen = None
        self.path = ""

    def find_by_path(self, text):
        self.path = text
        return Node(id=3, name="项目A", type=TYPE_FOLDER) if text == "草稿箱/项目A" else None

    def get_view(self, parent_id=None, depth=2, folders_only=True):
        self.seen = {"parent_id": parent_id, "depth": depth, "folders_only": folders_only}
        return {"parent": None, "items": [], "total": 0, "shown": 0,
                "depth": depth, "folders_only": folders_only, "cut": False}


class TestService(unittest.TestCase):
    def setUp(self):
        self.nodes = _FakeNodes()
        self.service = IngestService(self.nodes)

    def test_under_passes_through(self):
        self.service.tree(TreeQuery(under=650, depth=3, folders_only=False))
        self.assertEqual(self.nodes.seen, {"parent_id": 650, "depth": 3, "folders_only": False})

    def test_path_resolves_to_id(self):
        self.service.tree(TreeQuery(path="草稿箱/项目A"))
        self.assertEqual(self.nodes.path, "草稿箱/项目A")
        self.assertEqual(self.nodes.seen["parent_id"], 3)

    def test_under_and_path_conflict(self):
        with self.assertRaises(AppError) as ctx:
            self.service.tree(TreeQuery(under=1, path="草稿箱"))
        self.assertEqual(ctx.exception.code, "INVALID_ARG")


class TestHandler(unittest.TestCase):
    def setUp(self):
        self.nodes = _FakeNodes()
        self.api = IngestApi(IngestService(self.nodes))

    def test_defaults(self):
        payload = self.api.tree({})
        self.assertTrue(payload["ok"])
        self.assertEqual(self.nodes.seen, {"parent_id": None, "depth": 2, "folders_only": True})

    def test_params_mapped(self):
        payload = self.api.tree({"under": "650", "depth": 3, "folders_only": False})
        self.assertTrue(payload["ok"])
        self.assertEqual(self.nodes.seen, {"parent_id": 650, "depth": 3, "folders_only": False})

    def test_depth_zero_falls_back_to_two(self):
        self.api.tree({"depth": 0})
        self.assertEqual(self.nodes.seen["depth"], 2)

    def test_conflict_is_error_envelope(self):
        payload = self.api.tree({"under": 1, "path": "草稿箱"})
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"]["code"], "INVALID_ARG")


if __name__ == "__main__":
    unittest.main()