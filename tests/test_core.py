"""core 纯函数单测：不碰文件系统，不需要 UI。"""

from __future__ import annotations

import unittest

from app.core.models import Node, normalize_tags
from app.core.tag_path import (
    build_tag_tree, count_by_prefix, match_prefix, parse_tag_path,
)
from app.core.tree import (
    build_children_map, build_path, build_tree, depth_of, is_ancestor, iter_descendant_ids,
)


def make_nodes() -> list[Node]:
    return [
        Node(id=1, name="根A", parent_id=None, type="folder", order=1),
        Node(id=2, name="子1", parent_id=1, type="note", order=2),
        Node(id=3, name="子2", parent_id=1, type="folder", order=1),
        Node(id=4, name="孙", parent_id=3, type="note", order=1),
        Node(id=5, name="根B", parent_id=None, type="folder", order=2),
    ]


class TestModels(unittest.TestCase):
    def test_normalize_tags(self):
        self.assertEqual(normalize_tags(None), [])
        self.assertEqual(normalize_tags("观鸟"), ["观鸟"])
        self.assertEqual(normalize_tags([" a ", "a", ""]), ["a"])

    def test_unknown_fields_preserved(self):
        raw = {"id": 9, "name": "x", "password": "secret", "is_starred": True}
        node = Node.from_dict(raw)
        self.assertIn("password", node.extra)
        self.assertEqual(node.to_dict()["password"], "secret")

    def test_none_parent_and_order(self):
        node = Node.from_dict({"id": 1, "name": "a", "parent_id": None, "order": None})
        self.assertIsNone(node.parent_id)
        self.assertEqual(node.order, 0)


class TestTree(unittest.TestCase):
    def test_children_sorted_by_order(self):
        groups = build_children_map(make_nodes())
        self.assertEqual([n.id for n in groups[1]], [3, 2])

    def test_starred_pinned_to_top(self):
        """星标优先（置顶）：not is_starred → order → name，照抄旧软件的显示键。"""
        nodes = [
            Node(id=1, name="甲", parent_id=None, type="folder", order=1),
            Node(id=2, name="乙", parent_id=None, type="folder", order=2, is_starred=True),
            Node(id=3, name="丙", parent_id=None, type="folder", order=0),
        ]
        groups = build_children_map(nodes)
        self.assertEqual([n.id for n in groups[None]], [2, 3, 1])

    def test_build_tree_nested(self):
        tree = build_tree(make_nodes())
        self.assertEqual([n["id"] for n in tree], [1, 5])
        self.assertEqual(tree[0]["children"][0]["children"][0]["id"], 4)

    def test_orphan_becomes_root(self):
        nodes = [Node(id=1, name="孤儿", parent_id=999)]
        self.assertEqual(build_tree(nodes)[0]["id"], 1)

    def test_cycle_guard(self):
        nodes = [Node(id=1, name="a", parent_id=2), Node(id=2, name="b", parent_id=1)]
        self.assertEqual(build_tree(nodes), [])          # 互指成环 → 不输出，不崩

    def test_build_path(self):
        index = {n.id: n for n in make_nodes()}
        self.assertEqual([c["id"] for c in build_path(index, 4)], [1, 3, 4])
        self.assertEqual(build_path(index, 999), [])

    def test_descendants_and_depth(self):
        groups = build_children_map(make_nodes())
        self.assertEqual(sorted(iter_descendant_ids(groups, 1)), [1, 2, 3, 4])
        index = {n.id: n for n in make_nodes()}
        self.assertEqual(depth_of(index, 4), 2)
        self.assertEqual(depth_of(index, 1), 0)

    def test_is_ancestor(self):
        index = {n.id: n for n in make_nodes()}
        self.assertTrue(is_ancestor(index, 1, 4))
        self.assertFalse(is_ancestor(index, 4, 1))

    def test_tree_carries_reference_ids(self):
        """左树「🔗 引用」组靠这份清单：右键引用写进 target.referenced_node_ids。"""
        nodes = [
            Node(id=1, name="源", parent_id=None, type="note"),
            Node(id=2, name="引用方", parent_id=None, type="note",
                 referenced_node_ids=[1]),
        ]
        by_id = {n["id"]: n for n in build_tree(nodes)}
        self.assertEqual(by_id[2]["referenced_node_ids"], [1])
        self.assertNotIn("referenced_node_ids", by_id[1])   # 空清单不占键


class TestTagPath(unittest.TestCase):
    def test_parse_and_join(self):
        self.assertEqual(parse_tag_path("情绪/正面/愉悦"), ["情绪", "正面", "愉悦"])
        self.assertEqual(parse_tag_path(""), [])
        self.assertEqual(parse_tag_path("//a//b/"), ["a", "b"])

    def test_prefix_must_be_segment(self):
        self.assertTrue(match_prefix("情绪/正面/愉悦", "情绪"))
        self.assertTrue(match_prefix("情绪", "情绪"))
        self.assertFalse(match_prefix("情绪化", "情绪"))

    def test_count(self):
        tags = ["情绪/正面", "情绪/负面", "观鸟"]
        self.assertEqual(count_by_prefix(tags, "情绪"), 2)
        self.assertEqual(count_by_prefix(tags, "观鸟"), 1)

    def test_tree_structure_and_order(self):
        tree = build_tag_tree(
            ["情绪/正面/愉悦", "情绪/负面/紧张", "情绪/中性", "观鸟"],
            emotion_order=["正面", "中性", "负面"],
        )
        names = [n["name"] for n in tree]
        # 根层两个都不在 emotion_order 里，走「其余按名称」的码位序：情(U+60C5) 在 观(U+89C2) 前
        self.assertEqual(names, ["情绪", "观鸟"])
        emotion = next(n for n in tree if n["name"] == "情绪")
        self.assertEqual([c["name"] for c in emotion["children"]], ["正面", "中性", "负面"])
        self.assertEqual(emotion["count"], 3)


if __name__ == "__main__":
    unittest.main()
