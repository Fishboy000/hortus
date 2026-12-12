"""app/core/linktext.py 解析边界单测（只新增，不动已有用例）。

覆盖四条边界，断言值均为实测：
1. 围栏「没闭合」时不算代码块 —— 里面的 `[[x]]` 照样被抽成链接
2. 同名去重发生在 strip 之后：`[[a]]` 与 `[[ a ]]` 算同一个目标
3. 别名写法 `[[甲|乙]]` 不被拆开，整串当目标，且被 `looks_like_code` 判为代码残留
4. 空目标、全空白目标、超长目标（>120 字符）一律抽不出来

不碰文件系统，纯函数层。
"""

from __future__ import annotations

import unittest

from app.core.linktext import (
    collect_dangling,
    extract_links,
    looks_like_code,
    scan_links,
    strip_code,
)
from app.core.models import Node


class TestCodeFenceBoundary(unittest.TestCase):
    def test_unclosed_fence_does_not_protect(self):
        """只有一个 ``` 时 FENCE_RE 匹配不上，里面的 [[..]] 仍是链接。"""
        self.assertEqual(extract_links("```\n[[未闭合]]\n[[真链接]]"),
                         ["未闭合", "真链接"])

    def test_closed_fence_replaced_by_single_space(self):
        """整段围栏（含换行）被替换成一个空格，不是被删成空串。"""
        self.assertEqual(strip_code("```\n[[x]]\n```\n[[y]]"), " \n[[y]]")
        self.assertEqual(strip_code("~~~\n[[x]]\n~~~\n[[y]]"), " \n[[y]]")
        self.assertEqual(extract_links("```markdown\n[[x]]\n```\n[[y]]"), ["y"])

    def test_inline_code_pair_is_stripped(self):
        self.assertEqual(strip_code("用 `[[x]]` 和 [[y]]"), "用   和 [[y]]")
        self.assertEqual(extract_links("用 `[[x]]` 和 [[y]]"), ["y"])

    def test_fence_only_document_yields_no_link(self):
        """整篇都是代码块 → 一个链接都没有。"""
        self.assertEqual(extract_links("```\n[[甲]]\n[[乙]]\n```"), [])


class TestDedup(unittest.TestCase):
    def test_same_name_appears_once(self):
        self.assertEqual(extract_links("[[a]] [[a]] [[a]]"), ["a"])

    def test_whitespace_padded_name_dedups_with_bare(self):
        """strip 之后才去重：`[[ a ]]` 和 `[[a]]` 是同一个目标。"""
        self.assertEqual(extract_links("[[a]] [[ a ]]"), ["a"])
        self.assertEqual(extract_links("[[  a  ]] [[a]]"), ["a"])

    def test_first_occurrence_keeps_its_position(self):
        self.assertEqual(extract_links("[[b]] [[a]] [[b]] [[c]]"), ["b", "a", "c"])

    def test_scan_links_skips_nodes_without_links(self):
        nodes = [Node(id=1, name="甲"), Node(id=2, name="乙")]
        self.assertEqual(scan_links(nodes, {1: "[[x]]", 2: "无链接"}), {1: ["x"]})
        self.assertEqual(scan_links(nodes, {}), {})


class TestAlias(unittest.TestCase):
    def test_alias_is_not_split(self):
        """LINK_RE 不吃 `|`，别名整串当一个目标返回。"""
        self.assertEqual(extract_links("[[甲|乙]]"), ["甲|乙"])
        self.assertEqual(extract_links("[[甲 | 乙]]"), ["甲 | 乙"])

    def test_alias_target_counts_as_code_not_dangling(self):
        self.assertTrue(looks_like_code("甲|乙"))
        self.assertFalse(looks_like_code("甲"))
        scanned = {1: ["甲|乙", "真甲"]}
        by_id = {1: Node(id=1, name="源头")}
        sources, code_like = collect_dangling(scanned, {}, by_id)
        self.assertEqual(list(sources.keys()), ["真甲"])     # 别名不进断链清单
        self.assertEqual(code_like, 1)                       # 只计入代码残留计数
        self.assertEqual(sources["真甲"], [{"id": 1, "name": "源头"}])


class TestEmptyAndLength(unittest.TestCase):
    def test_empty_target_ignored(self):
        self.assertEqual(extract_links("[[]]"), [])
        self.assertEqual(extract_links("[[ ]]"), [])
        self.assertEqual(extract_links("[[  ]]"), [])
        self.assertEqual(extract_links("[[\n]]"), [])        # 跨行不是链接

    def test_no_bracket_at_all(self):
        self.assertEqual(extract_links("纯文本"), [])
        self.assertEqual(extract_links(""), [])
        self.assertEqual(strip_code("无代码 [[a]]"), "无代码 [[a]]")
        self.assertEqual(strip_code(""), "")

    def test_length_limit_is_120_chars(self):
        at_limit = "x" * 120
        self.assertEqual(extract_links(f"[[{at_limit}]]"), [at_limit])
        for over in (121, 130):
            self.assertEqual(extract_links(f"[[{'x' * over}]]"), [])


class TestMarkdownLinkPriority(unittest.TestCase):
    """`[[文字]](目标)` 是 Markdown 链接，不是双链。

    真实数据：节点 932《示例笔记》有 6 处 [[返回目录]](# 目录)，
    旧口径抽出「返回目录」这个并不存在的节点名 → 6 处误报断链。
    LINK_RE 还被 link_offsets / 改名联动 / fix_link 共用，所以 span 层也要验，
    免得断链清单修好了、正文改写工具却把链接文字当节点名去替换。
    """

    def test_bracket_then_paren_is_not_a_link(self):
        self.assertEqual(extract_links("[[返回目录]](# 目录)"), [])

    def test_link_variants_are_not_links(self):
        cases = [
            '[[x]](# 目录 "回到开头")',            # 带 title
            "[[x]](<https://example.com>)",         # 尖括号 URL
            "[[x]](https://example.com/p#anchor)",  # URL 带片段
            "[[x]](att_9169d0f9f3b4)",             # 附件
            "![[图]](attachments/a.png)",           # 双方括号图片
            "[[x]](https://example.com/p",          # 右括号没闭合：也不当双链
        ]
        for text in cases:
            with self.subTest(text=text):
                self.assertEqual(extract_links(text), [])

    def test_space_before_paren_stays_a_link(self):
        """标准 Markdown 里 [x] (y) 不算链接，空格不能让双链失效。"""
        self.assertEqual(extract_links("[[x]] (y)"), ["x"])

    def test_mixed_text_keeps_only_real_wikilinks(self):
        text = "[[返回目录]](# 目录) 见 [[小满]] 与 [[甲|乙]]，再 [[a]](url)"
        self.assertEqual(extract_links(text), ["小满", "甲|乙"])

    def test_code_block_and_markdown_link_together(self):
        self.assertEqual(extract_links("```\n[[x]]\n```\n[[y]](# 目录) [[z]]"), ["z"])

    def test_link_spans_skip_markdown_links(self):
        from app.core.link_offsets import link_spans
        text = "开头 [[返回目录]](# 目录) 中段 [[小满]]"
        spans = link_spans(text)
        self.assertEqual([s[2] for s in spans], ["小满"])
        self.assertEqual(text[spans[0][0]:spans[0][1]], "[[小满]]")

    def test_real_932_shape_has_no_dangling(self):
        """真实正文的形状（不读库）：目录 + 6 处返回目录 + 1 个真双链。"""
        body = ("# 目录\n[01 开端](# 01 开端)\n\n"
                "[[返回目录]](# 目录)\n正文 [[谢子丁]]\n[[返回目录]](# 目录)")
        self.assertEqual(extract_links(body), ["谢子丁"])

    def test_rename_sync_skips_markdown_links(self):
        """改名联动是唯一真会写盘的路径：不能把 Markdown 链接的文字当节点名替换。

        实测（2026-11-11 真实 node_contents.json 的 932）：`[[返回目录]](# 目录)`
        修好前会被 span 捕获，改名「返回目录」时生成 6 处正文改写计划；修好后
        命中 0 处、不生成编辑计划，而真双链「谢子丁」仍能正常联动。
        """
        from app.core.gardener_backlinks import _one

        class _Node:
            id = 1

        hits, _, edit = _one(_Node(), "[[返回目录]](# 目录)", "返回目录", "目录索引", None)
        self.assertEqual(hits, 0, "Markdown 链接的文字不是节点名，不该被改名联动命中")
        self.assertIsNone(edit, "命中 0 处就不该生成编辑计划")

        mixed = "[[返回目录]](# 目录) 与 [[谢子丁]]"
        hits, _, edit = _one(_Node(), mixed, "返回目录", "X", None)
        self.assertEqual(hits, 0)
        self.assertIsNone(edit)

        hits, _, edit = _one(_Node(), mixed, "谢子丁", "Y", None)
        self.assertEqual(hits, 1, "真双链仍要能改名联动")
        self.assertIsNotNone(edit)


if __name__ == "__main__":
    unittest.main()
