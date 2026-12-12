# -*- coding: utf-8 -*-
"""附件引用的边界行为：主归属自引用、重复 id、空白 id、搬家时别人的引用。

第一轮修的是「看得出 / 点得动」；这一轮钉的是**边界上的语义**，都是真实使用会撞上的：

- 在主归属节点上「加引用 / 移除引用」是空动作（记录里的 node_id 兜底，改了也看不见），
  老数据（node_id 为空、只靠 attachment_ids 记归属）上移除还会把整条搞失联；
- 脏数据里 attachment_ids 可能有重复 id，只 remove 一次会「点了没反应」；
- id 两端带空白：索引按剪过的查，写进去也得剪，否则存进去的引用读侧永远配不上；
- 搬一个被别人引用的原件，早先是把所有节点的引用一起清掉（真实库 41% 跨节点引用）。

全部临时目录，不碰真实附件。
"""

from __future__ import annotations

import unittest

from app.api.handlers.attachments import AttachmentsApi
from tests.test_attachment_ref import BaseRef


class TestRefOwnerBoundary(BaseRef):
    """主归属节点上的引用动作：一律空操作，且要把原因说清楚。"""

    def setUp(self):
        super().setUp()
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.mkfile("甲/a.txt")
        self.add_entry("att_a", "甲/a.txt", node_id=1)

    def test_add_ref_on_owner_is_noop(self):
        res = self.refs.add("att_a", 1)
        self.assertFalse(res["changed"])
        self.assertEqual(res["reason"], "owner")
        self.assertEqual([n.attachment_ids for n in self.store.nodes], [[], []])
        self.assertFalse(self.svc.node_attachments(1)[0]["is_ref"])

    def test_remove_ref_on_owner_is_noop(self):
        """原件上「移除引用」不能真去摘 attachment_ids——摘了会让人以为删掉了，
        实际记录里的 node_id 还兜着；老数据（node_id 空）则会整条失联。"""
        res = self.refs.remove("att_a", 1)
        self.assertFalse(res["changed"])
        self.assertEqual(res["reason"], "owner")
        self.assertEqual(len(self.svc.node_attachments(1)), 1)

    def test_remove_ref_on_legacy_owner_keeps_attachment(self):
        """老数据：node_id 为空，归属只写在 attachment_ids 上。移除引用必须被挡住。"""
        self.add_node(3, "丙", attachment_ids=["att_legacy"])
        self.mkfile("丙/c.txt")
        self.add_entry("att_legacy", "丙/c.txt", node_id=None, source_node_id=3)
        res = self.refs.remove("att_legacy", 3)
        self.assertFalse(res["changed"])
        self.assertEqual(res["reason"], "owner")
        self.assertEqual(len(self.svc.node_attachments(3)), 1)

    def test_add_ref_elsewhere_still_works(self):
        res = self.refs.add("att_a", 2)
        self.assertTrue(res["changed"])
        self.assertEqual(res["reason"], "")
        items = self.svc.node_attachments(2)
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["is_ref"])


class TestRefDirtyData(BaseRef):
    """脏数据：重复 id、带空白的 id、记录已经没了的悬挂引用。"""

    def setUp(self):
        super().setUp()
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.mkfile("甲/a.txt")
        self.add_entry("att_a", "甲/a.txt", node_id=1)

    def test_remove_ref_clears_duplicates_in_one_go(self):
        """attachment_ids 里同一个 id 出现两次：一次要摘干净，否则点了没反应。"""
        for node in self.store.nodes:
            if node.id == 2:
                node.attachment_ids = ["att_a", "att_a"]
        self.assertEqual(len(self.svc.node_attachments(2)), 1)
        res = self.refs.remove("att_a", 2)
        self.assertTrue(res["changed"])
        self.assertEqual(self.svc.node_attachments(2), [])

    def test_padded_id_is_trimmed_before_writing(self):
        """带空白的 id：查得到、也要按剪过的写进去，否则这条引用读侧永远配不上。"""
        res = self.refs.add("  att_a  ", 2)
        self.assertTrue(res["changed"])
        self.assertEqual(res["id"], "att_a")
        self.assertEqual([n.attachment_ids for n in self.store.nodes if n.id == 2], [["att_a"]])
        self.assertEqual(len(self.svc.node_attachments(2)), 1)

    def test_remove_ref_on_missing_record_reports_absent(self):
        """记录已经不在（索引重建 / 别处删了）：能摘，但要说是「本来就没有」。"""
        for node in self.store.nodes:
            if node.id == 2:
                node.attachment_ids = ["att_gone"]
        res = self.refs.remove("att_gone", 2)
        self.assertTrue(res["changed"])
        res2 = self.refs.remove("att_gone", 2)
        self.assertFalse(res2["changed"])
        self.assertEqual(res2["reason"], "absent")

    def test_add_ref_on_missing_record_still_errors(self):
        with self.assertRaises(Exception) as ctx:
            self.refs.add("att_gone", 2)
        self.assertEqual(getattr(ctx.exception, "code", ""), "ATTACHMENT_NOT_FOUND")


class TestMoveKeepsRefs(BaseRef):
    """搬家只摘旧归属，别人的引用不能跟着消失。"""

    def setUp(self):
        super().setUp()
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.add_node(3, "丙")
        self.mkfile("甲/a.txt")
        self.add_entry("att_a", "甲/a.txt", node_id=1)
        for node in self.store.nodes:
            if node.id == 1:
                node.attachment_ids = ["att_a"]
            if node.id == 2:
                node.attachment_ids = ["att_a"]        # 乙引用了甲的原件

    def test_relocate_keeps_other_nodes_reference(self):
        self.ops.move("att_a", 3, "relocate", 1)
        counts = self.svc.count_map()
        self.assertNotIn("1", counts)                  # 旧归属不再留
        self.assertEqual(counts.get("2"), 1)           # 乙的引用还在
        self.assertEqual(counts.get("3"), 1)           # 丙成了新归属
        self.assertTrue(self.svc.node_attachments(2)[0]["is_ref"])

    def test_repoint_also_keeps_other_nodes_reference(self):
        self.ops.move("att_a", 3, "repoint", 1)
        self.assertEqual(self.svc.count_map().get("2"), 1)

    def test_move_of_ref_layer_does_not_orphan_owner(self):
        """从引用层搬（接口允许、UI 不给入口）：新归属拿到它，旧归属与原引用层都清干净。"""
        self.ops.move("att_a", 3, "relocate", 2)
        self.assertNotIn("2", self.svc.count_map())
        self.assertIn("3", self.svc.count_map())

    def test_move_api_accepts_from_node_id(self):
        """接口层要认 from_node_id（前端三种入口都会带）；带字符串数字也行。"""
        api = AttachmentsApi(self.svc, self.ops,
                             {"maintenance": self.maint, "refs": self.refs})
        res = api.move({"id": "att_a", "node_id": "3", "mode": "repoint",
                        "from_node_id": "1"})
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["data"]["node_id"], 3)
        self.assertNotIn("1", self.svc.count_map())

    def test_add_ref_api_reports_reason(self):
        """前端靠 reason 决定提示文案（已存在 / 本来就归这儿 / 没有这条）。"""
        api = AttachmentsApi(self.svc, self.ops,
                             {"maintenance": self.maint, "refs": self.refs})
        fresh = api.add_ref({"id": "att_a", "node_id": 3})       # 丙还没有
        self.assertTrue(fresh["data"]["changed"])
        self.assertEqual(fresh["data"]["reason"], "")
        again = api.add_ref({"id": "att_a", "node_id": 3})
        self.assertFalse(again["data"]["changed"])
        self.assertEqual(again["data"]["reason"], "exists")
        owner = api.add_ref({"id": "att_a", "node_id": 1})
        self.assertEqual(owner["data"]["reason"], "owner")


class TestRefLocations(BaseRef):
    """删除前查「被哪些节点引用」，是确认页清单的数据源。"""

    def setUp(self):
        super().setUp()
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.add_node(3, "丙")
        self.mkfile("甲/a.txt")
        self.add_entry("att_a", "甲/a.txt", node_id=1)

    def test_excludes_owner(self):
        self.refs.add("att_a", 2)
        self.refs.add("att_a", 3)
        loc = self.refs.locations_of("att_a")
        self.assertEqual(sorted(r["node_id"] for r in loc), [2, 3])
        self.assertEqual({r["node_name"] for r in loc}, {"乙", "丙"})

    def test_empty_when_unreferenced(self):
        self.assertEqual(self.refs.locations_of("att_a"), [])

    def test_legacy_owner_not_counted_as_ref(self):
        """老数据 node_id 空、source_node_id 记归属：主归属不能被算进引用清单。"""
        self.add_node(4, "丁", attachment_ids=["att_legacy"])
        self.mkfile("丁/d.txt")
        self.add_entry("att_legacy", "丁/d.txt", node_id=None, source_node_id=4)
        self.refs.add("att_legacy", 2)
        loc = self.refs.locations_of("att_legacy")
        self.assertEqual([r["node_id"] for r in loc], [2])

    def test_unknown_id_returns_empty(self):
        self.assertEqual(self.refs.locations_of("att_gone"), [])

    def test_references_api_envelope(self):
        self.refs.add("att_a", 2)
        api = AttachmentsApi(self.svc, self.ops,
                             {"maintenance": self.maint, "refs": self.refs})
        res = api.references({"id": "att_a"})
        self.assertTrue(res["ok"], res)
        items = res["data"]["items"]
        self.assertEqual(sorted(r["node_id"] for r in items), [2])
        self.assertEqual(items[0]["node_name"], "乙")


if __name__ == "__main__":
    unittest.main()
