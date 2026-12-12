"""app/core/tree.py 排序与嵌套的边界单测（只新增，不动已有用例）。

断言值全部先跑一遍实测再写死，不靠推测：
- `sort_key` 三档口径的元组形状（星标 → order → 名称）
- 星标组内部仍按 order 排
- order 相同按名称，**按字符码点排**（`sort_key` 用的是 `name or ""`，没有 lower）
- 完全同键时保持输入顺序（Python sort 稳定）
- 无子项时 children 是 `[]`，不是 None
- 四层嵌套每一层都各自排序

不碰文件系统，纯函数层。
"""

from __future__ import annotations

import unittest

from app.core.models import Node
from app.core.tree import build_children_map, build_tree, insert_ordered, sort_key


def ids_of(nodes) -> list:
    return [n.id for n in nodes]


class TestSortKey(unittest.TestCase):
    def test_sort_key_three_tiers(self):
        """星标记在最前档：False 排在 True 前面。"""
        self.assertEqual(sort_key(Node(id=1, name="甲", order=1)), (True, 1, "甲"))
        self.assertEqual(sort_key(Node(id=2, name="乙", order=1, is_starred=True)), (False, 1, "乙"))

    def test_sort_key_falls_back_on_none(self):
        self.assertEqual(sort_key(Node(id=3, name="丙")), (True, 0, "丙"))
        self.assertEqual(sort_key(Node(id=4, name=None)), (True, 0, ""))


class TestStarredPinned(unittest.TestCase):
    def test_starred_beats_smaller_order(self):
        """order=9 的星标必须压住 order=0 的普通节点。"""
        nodes = [
            Node(id=1, name="A", order=0),
            Node(id=2, name="B", order=9, is_starred=True),
            Node(id=3, name="C", order=2),
        ]
        self.assertEqual(ids_of(build_children_map(nodes)[None]), [2, 1, 3])

    def test_starred_group_sorted_by_order(self):
        """星标只负责置顶，组内先后仍归 order 管。"""
        nodes = [
            Node(id=1, name="A", order=5, is_starred=True),
            Node(id=2, name="B", order=1, is_starred=True),
            Node(id=3, name="C", order=3, is_starred=True),
        ]
        self.assertEqual(ids_of(build_children_map(nodes)[None]), [2, 3, 1])

    def test_single_starred_pins_only_itself(self):
        """只有一个星标时，其余节点的相对顺序不变。"""
        nodes = [
            Node(id=1, name="A", order=1),
            Node(id=2, name="B", order=2),
            Node(id=3, name="C", order=3, is_starred=True),
        ]
        self.assertEqual(ids_of(build_children_map(nodes)[None]), [3, 1, 2])


class TestSameOrderByName(unittest.TestCase):
    def test_same_order_sorted_by_codepoint(self):
        """按字符码点排：'A'(0x41) < 'a'(0x61) < 'b'(0x62)，不是字典序的不区分大小写。"""
        nodes = [
            Node(id=1, name="b", order=7),
            Node(id=2, name="A", order=7),
            Node(id=3, name="a", order=7),
        ]
        self.assertEqual([n.name for n in build_children_map(nodes)[None]], ["A", "a", "b"])

    def test_same_order_chinese_by_codepoint(self):
        """丙(19993) < 乙(20057) < 甲(30002)，按码点不是按笔画/拼音。"""
        nodes = [
            Node(id=1, name="甲", order=7),
            Node(id=2, name="乙", order=7),
            Node(id=3, name="丙", order=7),
        ]
        self.assertEqual([n.name for n in build_children_map(nodes)[None]], ["丙", "乙", "甲"])

    def test_all_keys_equal_keeps_input_order(self):
        """排序键完全相同 → 保持输入顺序（list.sort 稳定）。"""
        nodes = [
            Node(id=1, name="same", order=1),
            Node(id=2, name="same", order=1),
            Node(id=3, name="same", order=1),
        ]
        self.assertEqual(ids_of(build_children_map(nodes)[None]), [1, 2, 3])


class TestEmptyChildren(unittest.TestCase):
    def test_leaf_node_has_empty_children(self):
        nodes = [Node(id=1, name="孤零零")]
        groups = build_children_map(nodes)
        self.assertEqual(list(groups.keys()), [None])
        self.assertEqual(groups.get(1), None)          # 没有子项时压根不建这个键

    def test_tree_leaf_children_is_empty_list(self):
        tree = build_tree([Node(id=1, name="孤零零")])
        self.assertEqual(len(tree), 1)
        self.assertEqual(tree[0]["children"], [])

    def test_folder_with_kids_vs_leaf(self):
        nodes = [
            Node(id=1, name="有子", parent_id=None, order=1),
            Node(id=2, name="独子", parent_id=1, order=1),
            Node(id=3, name="无子", parent_id=None, order=2),
        ]
        tree = build_tree(nodes)
        self.assertEqual([n["id"] for n in tree], [1, 3])
        self.assertEqual([c["id"] for c in tree[0]["children"]], [2])
        self.assertEqual(tree[1]["children"], [])
        self.assertEqual(tree[0]["children"][0]["children"], [])


class TestDeepNesting(unittest.TestCase):
    def _nodes(self):
        return [
            Node(id=1, name="L1a", parent_id=None, order=2),
            Node(id=2, name="L1b", parent_id=None, order=1),
            Node(id=3, name="L2b", parent_id=1, order=2),
            Node(id=4, name="L2a", parent_id=1, order=1),
            Node(id=5, name="L3b", parent_id=4, order=2),
            Node(id=6, name="L3a", parent_id=4, order=1),
            Node(id=7, name="L4", parent_id=6, order=1),
        ]

    def shape(self, rows) -> list:
        return [(n["id"], self.shape(n["children"])) for n in rows]

    def test_four_levels_sorted_at_every_level(self):
        tree = build_tree(self._nodes())
        self.assertEqual(self.shape(tree), [(2, []), (1, [(4, [(6, [(7, [])]), (5, [])]), (3, [])])])

    def test_deep_sort_independent_of_parent_order(self):
        """子层排序只在自己那一层生效，不会把兄弟层的位置带跑。"""
        groups = build_children_map(self._nodes())
        self.assertEqual(ids_of(groups[None]), [2, 1])
        self.assertEqual(ids_of(groups[1]), [4, 3])
        self.assertEqual(ids_of(groups[4]), [6, 5])
        self.assertEqual(ids_of(groups[6]), [7])
        self.assertEqual(groups.get(7), None)

    def test_starred_pin_applies_inside_deep_level(self):
        nodes = [
            Node(id=1, name="根", parent_id=None, order=1),
            Node(id=2, name="子A", parent_id=1, order=1),
            Node(id=3, name="子B", parent_id=1, order=9, is_starred=True),
        ]
        tree = build_tree(nodes)
        self.assertEqual([c["id"] for c in tree[0]["children"]], [3, 2])
        self.assertTrue(tree[0]["children"][0]["is_starred"])


class TestInsertOrdered(unittest.TestCase):
    """拖拽插位：`insert_ordered` 把节点塞进同层第几位，并夹进它自己的星标组。"""

    def siblings(self):
        """三层：星标 1 个在前，普通 3 个在后（显示顺序 A*, B, C, D）。"""
        return [
            Node(id=1, name="A", order=0, is_starred=True),
            Node(id=2, name="B", order=1),
            Node(id=3, name="C", order=2),
            Node(id=4, name="D", order=3),
        ]

    def test_insert_in_middle(self):
        """插到第 2 位：排在自己前面的是 B、C 两个普通节点。"""
        moving = Node(id=9, name="Z")
        ordered, pos = insert_ordered(self.siblings(), moving, 2)
        self.assertEqual(ids_of(ordered), [1, 2, 9, 3, 4])
        self.assertEqual(pos, 2)

    def test_insert_at_zero(self):
        """index=0 必须是合法值，不能被当成「没传」（0 是拖到最顶上的正常落点）。"""
        moving = Node(id=9, name="Z")
        ordered, pos = insert_ordered(self.siblings(), moving, 0)
        self.assertEqual(ids_of(ordered), [1, 9, 2, 3, 4])
        self.assertEqual(pos, 1)          # 被星标组挡在后面，不是 0

    def test_index_out_of_range_clamped(self):
        """越界不抛错，夹到该星标组的区间边界上。"""
        moving = Node(id=9, name="Z")
        self.assertEqual(ids_of(insert_ordered(self.siblings(), moving, 999)[0]),
                         [1, 2, 3, 4, 9])
        self.assertEqual(ids_of(insert_ordered(self.siblings(), moving, -5)[0]),
                         [1, 9, 2, 3, 4])

    def test_starred_group_is_a_hard_boundary(self):
        """普通节点插不进星标区，星标节点也插不到普通区中间。"""
        normal = Node(id=9, name="Z")
        ordered, pos = insert_ordered(self.siblings(), normal, 0)
        self.assertEqual(pos, 1)                                  # 星标 A 永远在最前
        starred = Node(id=8, name="S", is_starred=True)
        ordered, pos = insert_ordered(self.siblings(), starred, 3)
        self.assertEqual(ids_of(ordered), [1, 8, 2, 3, 4])
        self.assertEqual(pos, 1)                                  # 只能落在星标组末尾

    def test_moving_node_already_in_list_is_not_duplicated(self):
        """拖拽时被拖节点本来就在同一层：先摘掉再加回来，不能出现两份。"""
        moving = Node(id=3, name="C", order=2)
        ordered, pos = insert_ordered(self.siblings(), moving, 0)
        self.assertEqual(ids_of(ordered), [1, 3, 2, 4])
        self.assertEqual(pos, 1)

    def test_empty_parent(self):
        """空文件夹里放第一个节点。"""
        ordered, pos = insert_ordered([], Node(id=9, name="Z"), 5)
        self.assertEqual(ids_of(ordered), [9])
        self.assertEqual(pos, 0)


if __name__ == "__main__":
    unittest.main()
