# -*- coding: utf-8 -*-
"""附件类型筛选：后缀分组 + 条数口径 + 服务接线。

条数必须按「同一批命中」算：选中「图片」之后，影音/文档的数字不能跟着变小，
否则用户会以为那些东西本来就没命中。
"""

import unittest

from app.core import attachment_kind as ak
from tests.test_attachment_flow import BaseFlow


class TestKindOf(unittest.TestCase):
    def test_groups_ignore_case_and_dot(self):
        self.assertEqual(ak.kind_of("JPG"), ak.IMAGE)
        self.assertEqual(ak.kind_of(".png"), ak.IMAGE)
        self.assertEqual(ak.kind_of("docx"), ak.DOCUMENT)
        self.assertEqual(ak.kind_of("mp4"), ak.VIDEO)

    def test_audio_goes_with_video(self):
        self.assertEqual(ak.kind_of("m4a"), ak.VIDEO)

    def test_unknown_and_empty_are_other(self):
        self.assertEqual(ak.kind_of("zip"), ak.OTHER)
        self.assertEqual(ak.kind_of(""), ak.OTHER)
        self.assertEqual(ak.kind_of("净化示意图"), ak.OTHER)   # 真实库里有无后缀的名字


class TestCounts(unittest.TestCase):
    def items(self):
        return [{"suffix": "jpg"}, {"suffix": "jpeg"}, {"suffix": "mp4"},
                {"suffix": "docx"}, {"suffix": ""}]

    def test_counts_include_all(self):
        got = ak.counts(self.items())
        self.assertEqual(got[ak.ALL], 5)
        self.assertEqual(got[ak.IMAGE], 2)
        self.assertEqual(got[ak.VIDEO], 1)
        self.assertEqual(got[ak.DOCUMENT], 1)
        self.assertEqual(got[ak.OTHER], 1)

    def test_empty_batch(self):
        self.assertEqual(ak.counts([]), {ak.ALL: 0, ak.IMAGE: 0, ak.VIDEO: 0,
                                         ak.DOCUMENT: 0, ak.OTHER: 0})

    def test_pick_blank_means_all(self):
        self.assertEqual(len(ak.pick(self.items(), "")), 5)
        self.assertEqual(len(ak.pick(self.items(), ak.ALL)), 5)
        self.assertEqual(len(ak.pick(self.items(), ak.IMAGE)), 2)

    def test_page_counts_do_not_shrink_with_selection(self):
        page = ak.page(self.items(), ak.IMAGE)
        self.assertEqual(len(page["items"]), 2)
        self.assertEqual(page["counts"][ak.ALL], 5)
        self.assertEqual(page["counts"][ak.DOCUMENT], 1)


class TestServiceFilter(BaseFlow):
    def setUp(self):
        super().setUp()
        self.add_node(1, "标本")
        for name in ("蝴蝶标本.jpg", "标本盒.mp4", "标本记录.docx", "标本打包.zip"):
            self.mkfile(f"标本/{name}")
            self.add_entry(f"att_{name}", f"标本/{name}", node_id=1)

    def test_list_all_filters_by_kind(self):
        names = [it["name"] for it in self.svc.list_all(1, False, "标本", ak.IMAGE)]
        self.assertEqual(names, ["蝴蝶标本.jpg"])
        self.assertEqual(len(self.svc.list_all(1, False, "标本")), 4)

    def test_search_all_returns_whole_counts(self):
        page = self.svc.search_all(1, False, "标本", ak.VIDEO)
        self.assertEqual([it["name"] for it in page["items"]], ["标本盒.mp4"])
        self.assertEqual(page["counts"][ak.ALL], 4)
        self.assertEqual(page["counts"][ak.IMAGE], 1)
        self.assertEqual(page["counts"][ak.OTHER], 1)

    def test_keyword_and_kind_are_anded(self):
        page = self.svc.search_all(1, False, "蝴蝶", ak.VIDEO)
        self.assertEqual(page["items"], [])
        self.assertEqual(page["counts"][ak.ALL], 1)

    def test_scope_still_applies(self):
        self.add_node(2, "别的")
        self.mkfile("别的/别的图.jpg")
        self.add_entry("att_别的图.jpg", "别的/别的图.jpg", node_id=2)
        self.assertEqual(self.svc.search_all(1, False, "", "")["counts"][ak.ALL], 4)
        self.assertEqual(self.svc.search_all(None, False, "", "")["counts"][ak.ALL], 5)

    def test_recursive_covers_whole_subtree(self):
        """附件页跟着层级走：子层打开时是「该层 + 全部子孙」，不是只有本层。"""
        self.add_node(2, "子层", parent=1)
        self.add_node(3, "孙层", parent=2)
        self.add_node(9, "别处")
        for nid, name in ((2, "子图.jpg"), (3, "孙图.jpg"), (9, "别处的图.jpg")):
            self.mkfile(f"x/{name}")
            self.add_entry(f"att_{name}", f"x/{name}", node_id=nid)
        self.assertEqual(self.svc.search_all(1, False, "", "")["counts"][ak.ALL], 4)
        self.assertEqual(self.svc.search_all(1, True, "", "")["counts"][ak.ALL], 6)
        self.assertEqual(self.svc.search_all(2, True, "", "")["counts"][ak.ALL], 2)

    def test_kind_and_recursive_together(self):
        self.add_node(2, "子层", parent=1)
        self.mkfile("x/子层图.jpg")
        self.add_entry("att_子层图.jpg", "x/子层图.jpg", node_id=2)
        page = self.svc.search_all(1, True, "", ak.IMAGE)
        self.assertEqual(page["counts"][ak.ALL], 5)
        self.assertEqual(len(page["items"]), 2)          # 蝴蝶标本.jpg + 子层图.jpg
