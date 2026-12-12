"""回收站视图模型与恢复计划的单测。

每条用例都对着一个**真实存在**的坑，不是凑覆盖率：
- 两种结构并存（嵌套 / 扁平），字段名还不一样
- 扁平结构的 id 会重复（实测 510 出现两次）
- 父节点可能也被删了（在回收站里 / 已被彻底删）——两者要分开说
- 正文可能极长（实测最长一篇 22 万字），详情必须截断
- child_ids 里的子项可能已被单独彻底删，名字查不到但数量要算
"""

import unittest

from app.core.models import Node
from app.core.trashplan import plan_restore
from app.core.trashview import (
    STATE_GONE,
    STATE_OK,
    STATE_ROOT,
    STATE_TRASHED,
    Ctx,
    as_int,
    brief,
    children_of,
    detail,
    entry_count,
    fold_path,
    path_state,
    snippet,
)


def make_ctx(live=None, in_trash=None, snippet_len=200, path_max=3, detail_max=20000):
    nodes = {n.id: n for n in (live or [])}
    return Ctx(live=nodes, in_trash=in_trash or {}, snippet_len=snippet_len,
               path_max=path_max, detail_max=detail_max)


def flat_entry(**over):
    entry = {"id": 7, "name": "旧笔记", "type": "note", "content": "正文内容",
             "deleted_at": "2026-05-03 12:00:00", "original_parent_id": None,
             "child_ids": [], "tags": ["负面"], "is_starred": True,
             "created_at": "2026-05-01 09:00:00"}
    entry.update(over)
    return entry


def tree_entry(items, root_id=1, parent_id=None, name="根笔记"):
    return {"root_id": root_id, "root_name": name, "parent_id": parent_id,
            "deleted_at": "2026-05-03 12:00:00", "count": len(items),
            "items": items}


def tree_item(node_id, name, content="", type_="note", parent=None):
    node = {"id": node_id, "name": name, "type": type_}
    if parent is not None:
        node["parent_id"] = parent
    return {"node": node, "content": content}


class TestBrief(unittest.TestCase):
    def test_flat_entry_exposes_content_as_snippet(self):
        # 旧结构正文内联在 content 字段，早先的列表把它整个丢掉了
        item = brief(flat_entry(), 0, make_ctx())
        self.assertEqual(item["snippet"], "正文内容")
        self.assertEqual(item["content_len"], 4)
        self.assertEqual(item["type"], "note")
        self.assertEqual(item["tags"], ["负面"])
        self.assertTrue(item["starred"])

    def test_tree_entry_snippet_comes_from_root_item(self):
        entry = tree_entry([tree_item(1, "根", "根正文"), tree_item(2, "子", "子正文")])
        item = brief(entry, 0, make_ctx())
        self.assertEqual(item["snippet"], "根正文")
        self.assertEqual(item["child_names"], ["子"])

    def test_snippet_flattens_newlines_and_truncates(self):
        text = "第一行\n\n第二行   第三行"
        self.assertEqual(snippet(text, 100), "第一行 第二行 第三行")
        self.assertTrue(snippet("x" * 50, 10).endswith("…"))
        self.assertEqual(len(snippet("x" * 50, 10)), 11)

    def test_broken_entry_still_listed(self):
        # 结构坏掉也要占一个下标，否则用户没法把它删掉
        item = brief("不是字典", 3, make_ctx())
        self.assertEqual(item["index"], 3)
        self.assertTrue(item["broken"])
        self.assertEqual(item["name"], "（损坏的条目）")


class TestCount(unittest.TestCase):
    def test_flat_count_uses_child_ids_not_resolvable_names(self):
        # 子项已被单独彻底删掉、名字查不到，但它确实曾被一起删，数量要算
        entry = flat_entry(child_ids=[11, 12])
        self.assertEqual(entry_count(entry, children_of(entry, make_ctx())), 3)

    def test_flat_child_names_mark_deleted_ones(self):
        entry = flat_entry(child_ids=[11, 12])
        kids = children_of(entry, make_ctx(in_trash={11: "还在的"}))
        self.assertEqual(kids[0]["name"], "还在的")
        self.assertEqual(kids[1]["name"], "（已彻底删除）")

    def test_tree_count_excludes_root(self):
        entry = tree_entry([tree_item(1, "根"), tree_item(2, "子"), tree_item(3, "孙")])
        kids = children_of(entry, make_ctx())
        self.assertEqual(len(kids), 2)
        self.assertEqual(entry_count(entry, kids), 3)

    def test_dirty_count_and_child_ids_do_not_break_list(self):
        """导入 / 手改出来的坏 count、字符串 child_ids 不能让整个列表崩。"""
        tree = {"root_id": 1, "items": [], "count": "abc"}
        item = brief(tree, 0, make_ctx())
        self.assertEqual(item["count"], 1)
        self.assertFalse(item["broken"])
        self.assertEqual(entry_count({"name": "x", "child_ids": "12"},
                                     make_ctx()), 1)
        self.assertEqual(children_of({"name": "x", "child_ids": "12"},
                                     make_ctx()), [])

    def test_non_finite_count_is_treated_as_missing(self):
        self.assertIsNone(as_int(float("inf")))
        self.assertIsNone(as_int(float("nan")))


class TestPath(unittest.TestCase):
    def test_root_when_no_parent(self):
        self.assertEqual(path_state(flat_entry(), make_ctx())[2], STATE_ROOT)

    def test_ok_uses_live_parent_chain(self):
        live = [Node(id=1, name="日常琐记"), Node(id=2, name="1.晒晒太阳", parent_id=1)]
        entry = flat_entry(original_parent_id=2)
        shown, full, state = path_state(entry, make_ctx(live=live))
        self.assertEqual(state, STATE_OK)
        self.assertEqual(full, "日常琐记 / 1.晒晒太阳")
        self.assertEqual(shown, full)

    def test_fold_keeps_tail_when_too_deep(self):
        live = [Node(id=1, name="a"), Node(id=2, name="b", parent_id=1),
                Node(id=3, name="c", parent_id=2), Node(id=4, name="d", parent_id=3)]
        shown, full, _ = path_state(flat_entry(original_parent_id=4), make_ctx(live=live))
        self.assertEqual(full, "a / b / c / d")
        self.assertEqual(shown, "… / c / d")

    def test_fold_edge_cases(self):
        self.assertEqual(fold_path(["a", "b"], 3), "a / b")
        self.assertEqual(fold_path(["a", "b", "c", "d"], 1), "a / b / c / d")

    def test_trashed_when_parent_also_in_trash(self):
        # 实测：511「22222」的父 510 也在这批删除里，不能说成「原位置已删除」
        entry = flat_entry(original_parent_id=510)
        shown, _, state = path_state(entry, make_ctx(in_trash={510: "1111"}))
        self.assertEqual(state, STATE_TRASHED)
        self.assertIn("1111", shown)

    def test_gone_when_parent_purged(self):
        entry = flat_entry(original_parent_id=999)
        self.assertEqual(path_state(entry, make_ctx())[2], STATE_GONE)


class TestDetail(unittest.TestCase):
    def test_detail_returns_full_content_when_short(self):
        d = detail(flat_entry(), 0, make_ctx())
        self.assertEqual(d["content"], "正文内容")
        self.assertFalse(d["truncated"])
        self.assertEqual(d["full_len"], 4)

    def test_detail_truncates_huge_content(self):
        # 实测最长一篇 22 万字，全返会把界面拖死
        huge = "字" * 500
        d = detail(flat_entry(content=huge), 0, make_ctx(detail_max=100))
        self.assertTrue(d["truncated"])
        self.assertEqual(len(d["content"]), 100)
        self.assertEqual(d["full_len"], 500)

    def test_detail_lists_children(self):
        entry = tree_entry([tree_item(1, "根", "x"), tree_item(2, "子", "yy")])
        kids = detail(entry, 0, make_ctx())["children"]
        self.assertEqual(kids[0]["name"], "子")
        self.assertEqual(kids[0]["content_len"], 2)


class TestPlanRestore(unittest.TestCase):
    def test_flat_keeps_id_when_free(self):
        nodes, texts = plan_restore(flat_entry(), set(), 100)
        self.assertEqual(nodes[0].id, 7)
        self.assertEqual(texts[7], "正文内容")

    def test_flat_reassigns_on_conflict(self):
        # 快照 id 已被新节点占用，直接覆盖会毁掉现存节点
        nodes, texts = plan_restore(flat_entry(), {7}, 100)
        self.assertEqual(nodes[0].id, 100)
        self.assertEqual(texts[100], "正文内容")

    def test_tree_remaps_whole_batch_and_keeps_hierarchy(self):
        entry = tree_entry([tree_item(1, "根"), tree_item(2, "子", parent=1)], root_id=1)
        nodes, _ = plan_restore(entry, {1, 2}, 50)
        ids = {n.name: n.id for n in nodes}
        self.assertEqual(ids["根"], 50)
        self.assertEqual(ids["子"], 51)
        self.assertEqual(nodes[1].parent_id, ids["根"])

    def test_tree_child_without_parent_field_lands_under_root(self):
        # 快照里子节点缺 parent_id 时不能散架，至少挂到根节点同一层
        entry = tree_entry([tree_item(1, "根"), tree_item(2, "子")], root_id=1)
        nodes, _ = plan_restore(entry, set(), 50)
        self.assertEqual(nodes[0].id, 1)
        self.assertEqual(nodes[1].id, 2)

    def test_parent_gone_falls_back_to_root(self):
        nodes, _ = plan_restore(flat_entry(original_parent_id=999), set(), 100)
        self.assertIsNone(nodes[0].parent_id)


if __name__ == "__main__":
    unittest.main()
