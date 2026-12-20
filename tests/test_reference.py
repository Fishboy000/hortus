"""引用与反链单测。

四个坑都是拿真实数据量出来的，不是臆想（下文节点名已脱敏，出现次数、id 与判据未改）：
1. 代码块/行内代码里的 [[示例]] 不是链接（真实数据 31 个断链里 10 个是这类噪声）
2. 重名节点（真实数据「陶罐」有 3 个）
3. 断链要能推荐近似名（[[老张]] 应为「老陈」，真实数据出现 4 次）
4. referenced_node_ids 是第二套机制，只读 [[..]] 会漏掉 21 条关系

全部用临时目录建库，不碰真实数据。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core.linktext import (
    extract_links,
    link_snippet,
    looks_like_code,
    name_hints,
    strip_code,
)
from app.core.models import Node
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AppError
from app.services.reference_service import ReferenceService


class TestPureFunctions(unittest.TestCase):
    """纯函数层：判据必须能被单独验证。"""

    def test_fenced_code_block_is_ignored(self):
        # 脱敏样例：节点 767「18 笔记怎么管」的 markdown 示例块
        text = "正文[[真链接]]\n```markdown\n这是[[张三]]的故事\n```\n结尾[[另一个]]"
        self.assertEqual(extract_links(text), ["真链接", "另一个"])

    def test_inline_code_is_ignored(self):
        # 脱敏样例：节点 767「在Markdown中使用 `[[节点名称]]` 创建内部链接」
        text = "使用 `[[节点名称]]` 创建链接，比如 [[老陈]]"
        self.assertEqual(extract_links(text), ["老陈"])

    def test_tilde_fence_is_ignored(self):
        self.assertEqual(extract_links("~~~\n[[示例]]\n~~~\n[[真的]]"), ["真的"])

    def test_extract_keeps_order_and_dedups(self):
        self.assertEqual(extract_links("[[b]] 然后 [[a]] 又 [[b]]"), ["b", "a"])

    def test_extract_ignores_empty_and_multiline(self):
        self.assertEqual(extract_links("[[]]"), [])
        self.assertEqual(extract_links("[[含\n换行]]"), [])

    def test_strip_code_leaves_plain_text(self):
        self.assertEqual(strip_code("没有代码 [[a]]"), "没有代码 [[a]]")
        self.assertEqual(strip_code(""), "")

    def test_looks_like_code_detects_source_residue(self):
        # 脱敏样例：节点 462「3.0 老代码」里贴的源码
        self.assertTrue(looks_like_code("{current_name}"))
        self.assertTrue(looks_like_code("') and part.endswith('"))
        self.assertTrue(looks_like_code(""))
        # 正常中文笔记名不该被误判
        self.assertFalse(looks_like_code("笔记名称"))
        self.assertFalse(looks_like_code("（2026.5.5）小郑的套圈游戏"))

    def test_name_hints_suggests_laochen(self):
        # 脱敏样例：[[老张]] 写错，实际节点叫「老陈」
        hints = name_hints("老张", ["老陈", "阿赵", "小满", "陶罐", "小郑"])
        self.assertIn("老陈", hints)

    def test_name_hints_prefers_closest_length(self):
        # 真实坑：difflib.get_close_matches 同分顺序不定，实测让「老张的宝贝」
        # 排在「老陈」前面。长度接近的短名必须优先。
        hints = name_hints("老张", ["老张的宝贝", "老陈", "老崔"])
        self.assertLess(hints.index("老陈"), hints.index("老张的宝贝"))

    def test_name_hints_handles_empty(self):
        self.assertEqual(name_hints("", ["老陈"]), [])
        self.assertEqual(name_hints("老陈", []), [])

    def test_link_snippet_is_single_line(self):
        snip = link_snippet("前一行\n引用[[老陈]]的话\n后一行", "老陈")
        self.assertIn("[[老陈]]", snip)
        self.assertNotIn("\n", snip)


class BaseRef(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.garden = root / "garden.json"
        self.contents = root / "node_contents.json"
        atomic_write(self.garden, {"nodes": [], "trash": []})
        atomic_write(self.contents, {})

        self.store = GardenStore(self.garden, self.contents)
        self.store.load()
        self.node_repo = NodeRepo(self.store)
        self.content_repo = ContentRepo(self.store)
        self.ref = ReferenceService(self.node_repo, self.content_repo)

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, nid: int, name: str, body: str = "", refs: list | None = None) -> Node:
        node = Node(id=nid, name=name, type="note", referenced_node_ids=refs or [])
        self.node_repo.add(node)
        if body:
            self.content_repo.save(nid, body)
        return node


class TestBacklinks(BaseRef):
    def test_link_in_body_is_backlink(self):
        self.add(1, "老陈")
        self.add(2, "日记", "今天和[[老陈]]一起吃饭")
        data = self.ref.backlinks(1)
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["items"][0]["name"], "日记")
        self.assertEqual(data["items"][0]["via"], "link")
        self.assertIn("[[老陈]]", data["items"][0]["snippet"])

    def test_referenced_ids_is_also_backlink(self):
        # 真实数据有 21 条只走这条路，漏了就是漏一半关系
        self.add(1, "阿豪")
        self.add(2, "阿豪的歌单", refs=[1])
        data = self.ref.backlinks(1)
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["items"][0]["via"], "ref")

    def test_self_is_excluded(self):
        self.add(1, "自己", "我引用我自己[[自己]]", refs=[1])
        self.assertEqual(self.ref.backlinks(1)["total"], 0)

    def test_duplicate_name_marks_shared(self):
        # 真实数据「陶罐」有 3 个节点，反链是共享的，必须提示
        self.add(1, "陶罐")
        self.add(2, "陶罐")
        self.add(3, "记录", "看到[[陶罐]]不错")
        data = self.ref.backlinks(1)
        self.assertTrue(data["shared"])
        self.assertEqual(data["total"], 1)

    def test_link_inside_code_block_is_not_backlink(self):
        self.add(1, "张三")
        self.add(2, "说明", "```\n引用[[张三]]\n```")
        self.assertEqual(self.ref.backlinks(1)["total"], 0)

    def test_link_sorted_before_ref(self):
        self.add(1, "目标")
        self.add(2, "甲", refs=[1])
        self.add(3, "乙", "看[[目标]]")
        items = self.ref.backlinks(1)["items"]
        self.assertEqual([it["via"] for it in items], ["link", "ref"])

    def test_missing_node_raises(self):
        with self.assertRaises(AppError):
            self.ref.backlinks(999)


class TestOutlinks(BaseRef):
    def test_four_states(self):
        self.add(1, "源头", "[[好的]] [[坏的]] [[重复]]\n```\n[[代码里的]]\n```")
        self.add(2, "好的")
        self.add(3, "重复")
        self.add(4, "重复")
        states = {it["text"]: it["state"] for it in self.ref.outlinks(1)["items"]}
        self.assertEqual(states["好的"], "ok")
        self.assertEqual(states["坏的"], "dangling")
        self.assertEqual(states["重复"], "ambiguous")

    def test_code_block_link_absent_from_outlinks(self):
        self.add(1, "源头", "```\n[[张三]]\n```")
        self.assertEqual(self.ref.outlinks(1)["total"], 0)

    def test_dangling_carries_hints(self):
        self.add(1, "日记", "今天和[[老张]]一起")
        self.add(2, "老陈")
        item = self.ref.outlinks(1)["items"][0]
        self.assertEqual(item["state"], "dangling")
        self.assertIn("老陈", item["hints"])

    def test_counts_are_complete(self):
        self.add(1, "源头", "[[a]] [[b]]")
        self.add(2, "a")
        counts = self.ref.outlinks(1)["counts"]
        self.assertEqual(set(counts), {"ok", "ambiguous", "dangling", "code"})
        self.assertEqual(counts["ok"], 1)
        self.assertEqual(counts["dangling"], 1)

    def test_ref_ids_included_and_missing_ref_marked(self):
        self.add(1, "源头", refs=[2, 404])
        self.add(2, "存在")
        items = self.ref.outlinks(1)["items"]
        self.assertEqual([it["state"] for it in items], ["ok", "dangling"])
        self.assertEqual(items[0]["via"], "ref")

    def test_ref_ids_deduped(self):
        self.add(1, "源头", refs=[2, 2])
        self.add(2, "存在")
        self.assertEqual(self.ref.outlinks(1)["total"], 1)


class TestDangling(BaseRef):
    def test_sorted_by_count(self):
        self.add(1, "甲", "[[少见]]")
        self.add(2, "乙", "[[高频]] [[高频]]")
        self.add(3, "丙", "[[高频]]")
        items = self.ref.dangling()["items"]
        self.assertEqual(items[0]["text"], "高频")
        self.assertEqual(items[0]["count"], 2)

    def test_code_like_counted_separately(self):
        self.add(1, "源码", 'f"[[{current_name}]]" 和 [[真断链]]')
        data = self.ref.dangling()
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["items"][0]["text"], "真断链")
        self.assertEqual(data["code_like"], 1)

    def test_resolved_links_are_not_dangling(self):
        self.add(1, "甲", "[[乙]]")
        self.add(2, "乙")
        self.assertEqual(self.ref.dangling()["total"], 0)

    def test_sources_listed(self):
        self.add(1, "甲", "[[幽灵]]")
        self.add(2, "乙", "[[幽灵]]")
        item = self.ref.dangling()["items"][0]
        self.assertEqual(item["count"], 2)
        self.assertEqual({s["name"] for s in item["sources"]}, {"甲", "乙"})

    def test_limit_applies(self):
        for i in range(1, 6):
            self.add(i, f"笔记{i}", f"[[幽灵{i}]]")
        self.assertEqual(len(self.ref.dangling(limit=2)["items"]), 2)
        self.assertEqual(self.ref.dangling(limit=2)["total"], 5)


class TestStats(BaseRef):
    def test_top_linked(self):
        self.add(1, "热门")
        self.add(2, "甲", "[[热门]]")
        self.add(3, "乙", "[[热门]]")
        stats = self.ref.stats()
        self.assertEqual(stats["top_linked"][0]["name"], "热门")
        self.assertEqual(stats["top_linked"][0]["count"], 2)

    def test_counts(self):
        self.add(1, "甲", "[[乙]] [[幽灵]]")
        self.add(2, "乙")
        self.add(3, "丙", refs=[2])
        stats = self.ref.stats()
        self.assertEqual(stats["nodes"], 3)
        self.assertEqual(stats["linked_nodes"], 1)
        self.assertEqual(stats["links"], 2)
        self.assertEqual(stats["dangling"], 1)
        self.assertEqual(stats["referenced"], 1)

    def test_empty_garden_does_not_crash(self):
        stats = self.ref.stats()
        self.assertEqual(stats["nodes"], 0)
        self.assertEqual(stats["top_linked"], [])
        self.assertEqual(self.ref.dangling()["total"], 0)

    def test_ambiguous_counted(self):
        self.add(1, "重名")
        self.add(2, "重名")
        self.assertEqual(self.ref.stats()["ambiguous"], 1)


if __name__ == "__main__":
    unittest.main()
