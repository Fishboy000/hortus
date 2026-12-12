# -*- coding: utf-8 -*-
"""附件归属口径：树徽标 / 树内附件组 / 正文预览区必须说同一句话。

真实库里 410 条老记录的 node_id 是空的，归属只写在 `node.attachment_ids` 上。
只数 node_id 的话，72 个节点的附件组根本不画（界面写「此文件夹为空」）、
94 个节点徽标偏小，而正文预览区（node_attachments）照常列出——
用户看到的就是「明明有附件，树里是空的」。
"""

import unittest

from tests.test_attachment_flow import BaseFlow


class TestOwnership(BaseFlow):
    def setUp(self):
        super().setUp()
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.add_node(3, "丙", parent=1)

    def refs(self, node_id: int, value) -> None:
        """写某个节点的 attachment_ids（store.nodes 是可变投影，改完即生效）。"""
        for node in self.store.nodes:
            if node.id == node_id:
                node.attachment_ids = list(value)
                return
        raise AssertionError(f"节点不存在：{node_id}")

    def test_reference_only_attachment_counts_everywhere(self):
        """node_id 为空、只有引用：计数、预览区、附件组、总览四处都得是 3。"""
        for name in ("a.jpg", "b.jpg", "c.jpg"):
            self.mkfile(f"甲/{name}")
            self.add_entry(f"att_{name[0]}", f"甲/{name}", node_id=None)
        self.refs(1, ["att_a", "att_b", "att_c"])
        self.assertEqual(self.svc.count_map().get("1"), 3)
        self.assertEqual(len(self.svc.node_attachments(1)), 3)
        self.assertEqual(len(self.svc.list_all(1, False, "")), 3)
        self.assertEqual(len(self.svc.list_all(None, False, "")), 3)

    def test_foreign_owner_referenced_by_other_node_counts_both(self):
        """记录归 2、又被 1 引用：两边都算——这是既有 OR 语义，不收敛。"""
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=2)
        self.refs(1, ["att_a"])
        self.assertEqual(self.svc.count_map(), {"1": 1, "2": 1})
        self.assertEqual([i["id"] for i in self.svc.list_all(1, False, "")], ["att_a"])
        self.assertEqual([i["id"] for i in self.svc.list_all(2, False, "")], ["att_a"])

    def test_dangling_ref_is_not_counted(self):
        """attachment_ids 指向已不存在的记录：不能虚增条数（列表里本来也没有）。"""
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        self.refs(1, ["att_a", "att_gone"])
        self.assertEqual(self.svc.count_map(), {"1": 1})
        self.assertEqual(len(self.svc.node_attachments(1)), 1)
        self.assertEqual(len(self.svc.list_all(1, False, "")), 1)

    def test_recursive_scope_includes_child_reference(self):
        """递归总览：子节点引用的附件也要算进来，且同一 id 不重复。"""
        self.mkfile("甲/丙/c.jpg")
        self.add_entry("att_c", "甲/丙/c.jpg", node_id=None)
        self.refs(3, ["att_c"])
        self.assertEqual(self.svc.count_map(), {"3": 1})
        self.assertEqual([i["id"] for i in self.svc.list_all(1, True, "")], ["att_c"])
        self.assertEqual([i["id"] for i in self.svc.list_all(1, False, "")], [])

    def test_move_then_counts_stay_in_sync(self):
        """引用型附件被移动到别处：源节点计数归零，目标节点 +1，列表同步。

        `from_node_id` 就是「从哪一层发起的移动」——前端三种入口（树内附件组 / 正文卡片 /
        左栏总览）都知道自己挂在哪一层，必须带上；不带的话后端只能按记录里的主归属猜，
        这条老数据的主归属是空的，猜不出来。
        """
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=None)
        self.refs(1, ["att_a"])
        self.ops.move("att_a", 2, "relocate", 1)
        counts = self.svc.count_map()
        self.assertNotIn("1", counts)
        self.assertEqual(counts.get("2"), 1)
        self.assertEqual(len(self.svc.list_all(1, False, "")), 0)
        self.assertEqual(len(self.svc.list_all(2, False, "")), 1)

    def test_move_keeps_other_nodes_reference(self):
        """搬原件只摘旧归属，别的节点挂着的引用不能跟着消失（真实库 41% 跨节点引用）。"""
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=1)
        self.refs(1, ["att_a"])
        self.refs(2, ["att_a"])                       # 乙引用了甲的原件
        self.ops.move("att_a", 3, "relocate", 1)
        counts = self.svc.count_map()
        self.assertEqual(counts.get("2"), 1)          # 乙的引用还在
        self.assertEqual(counts.get("3"), 1)          # 丙成了新归属
        self.assertNotIn("1", counts)                 # 旧归属不再留
        self.assertTrue(self.svc.node_attachments(2)[0]["is_ref"])

    def test_move_from_ref_layer_keeps_owner(self):
        """从「引用层」发起移动（接口层面允许，UI 不给这个入口）：仍按「搬家」处理——
        新节点成为主归属，旧归属的那一份摘掉；发起层本来就只是引用，一并清掉。"""
        self.mkfile("甲/a.jpg")
        self.add_entry("att_a", "甲/a.jpg", node_id=2)
        self.refs(2, ["att_a"])
        self.refs(1, ["att_a"])                       # 甲引用乙的原件
        self.ops.move("att_a", 3, "relocate", 1)      # 从甲那一层发起
        self.assertEqual(self.svc.count_map(), {"3": 1})
        self.assertEqual([i["id"] for i in self.svc.node_attachments(3)], ["att_a"])


if __name__ == "__main__":
    unittest.main()
