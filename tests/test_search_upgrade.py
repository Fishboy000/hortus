"""检索升级：分词 AND、名称精度、近似容错与拼音首字母。

钉住三件事：
1. 多词必须全部命中（AND），跨标题与正文也算；
2. 近似只在严格命中为零时启用，正常搜索不被模糊结果稀释；
3. 拼音首字母是最后一级兜底，没装 pypinyin 时整条链路照常。
"""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

from app.core.models import Node
from app.services.search_service import SearchService

try:
    import pypinyin  # noqa: F401 - 只用来决定是否跳过拼音用例
    HAS_PINYIN = True
except Exception:                       # noqa: BLE001
    HAS_PINYIN = False


class FakeNodes:
    def __init__(self, nodes: list):
        self.nodes = nodes

    def all(self) -> list:
        return self.nodes


class FakeContents:
    def __init__(self, texts: dict):
        self.texts = texts

    def all_texts(self) -> dict:
        return self.texts


def make_search(nodes: list, texts: dict) -> SearchService:
    return SearchService(FakeNodes(nodes), FakeContents(texts))


NODES = [Node(id=1, name="净化流程", type="note"),
         Node(id=2, name="净化", type="note"),
         Node(id=3, name="超滤膜更换", type="note")]


class TestTermsAnd(unittest.TestCase):
    def test_multi_term_requires_every_word(self):
        texts = {1: "先超滤，再活性炭", 2: "只有净化", 3: "超滤膜"}
        hits = make_search(NODES, texts).query("净化 超滤")
        self.assertEqual([h["id"] for h in hits], [1])

    def test_terms_may_split_between_name_and_body(self):
        hits = make_search(NODES, {1: "活性炭吸附"}).query("净化 活性炭")
        self.assertEqual([h["id"] for h in hits], [1])
        self.assertEqual(hits[0]["matched_in"], "content")

    def test_single_word_still_plain_substring(self):
        hits = make_search(NODES, {1: "净化流程说明"}).query("净化")
        self.assertEqual([h["id"] for h in hits], [2, 1])   # 整名相等 > 名称包含


class TestNamePrecision(unittest.TestCase):
    def test_exact_outranks_prefix_and_contains(self):
        nodes = [Node(id=1, name="净化流程详解", type="note"),
                 Node(id=2, name="净化流程", type="note"),
                 Node(id=3, name="我的净化流程", type="note")]
        hits = make_search(nodes, {}).query("净化流程")
        self.assertEqual([h["id"] for h in hits], [2, 1, 3])

    def test_name_hit_outranks_body_hit(self):
        nodes = [Node(id=1, name="无关", type="note"),
                 Node(id=2, name="净化流程", type="note")]
        hits = make_search(nodes, {1: "净化流程"}).query("净化流程")
        self.assertEqual([h["id"] for h in hits], [2, 1])


class TestFuzzyFallback(unittest.TestCase):
    def test_typo_in_name_is_found_when_nothing_strict(self):
        nodes = [Node(id=1, name="净化流程", type="note")]
        hits = make_search(nodes, {}).query("净化留程")
        self.assertEqual([h["id"] for h in hits], [1])
        self.assertEqual(hits[0]["approx"], "fuzzy")

    def test_reordered_chars_are_not_a_match(self):
        nodes = [Node(id=1, name="净化流程", type="note")]
        self.assertEqual(make_search(nodes, {}).query("流程净化"), [])

    def test_short_query_gets_no_fuzzy(self):
        nodes = [Node(id=1, name="净化流程", type="note")]
        self.assertEqual(make_search(nodes, {}).query("净化留"), [])

    def test_fuzzy_never_runs_when_strict_hits_exist(self):
        nodes = [Node(id=1, name="净化流程", type="note"),
                 Node(id=2, name="净化留程", type="note")]
        hits = make_search(nodes, {}).query("净化流程")
        self.assertEqual([h["id"] for h in hits], [1])   # 2 只有近似能中，严格命中存在时不放它进来


class TestPinyinFallback(unittest.TestCase):
    @unittest.skipUnless(HAS_PINYIN, "未安装 pypinyin")
    def test_initials_find_chinese_name(self):
        nodes = [Node(id=1, name="净化流程", type="note")]
        hits = make_search(nodes, {}).query("jhlc")
        self.assertEqual([h["id"] for h in hits], [1])
        self.assertEqual(hits[0]["approx"], "pinyin")

    @unittest.skipUnless(HAS_PINYIN, "未安装 pypinyin")
    def test_initials_are_lowercased(self):
        nodes = [Node(id=1, name="净化流程", type="note")]
        self.assertEqual([h["id"] for h in make_search(nodes, {}).query("JHLC")], [1])

    @unittest.skipUnless(HAS_PINYIN, "未安装 pypinyin")
    def test_strict_english_still_wins(self):
        nodes = [Node(id=1, name="jhlc 笔记", type="note"),
                 Node(id=2, name="净化流程", type="note")]
        hits = make_search(nodes, {}).query("jhlc")
        self.assertEqual([h["id"] for h in hits], [1])   # 有严格命中就不混入拼音结果


class TestLazyPinyinImport(unittest.TestCase):
    def _run(self, code: str) -> str:
        root = Path(__file__).resolve().parents[1]
        out = subprocess.run(
            [sys.executable, "-c", code],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
        )
        return out.stdout.strip()

    def test_search_text_does_not_import_pypinyin_on_load(self):
        """启动路径不能为了拼音兜底提前导入 pypinyin。"""
        code = "import sys; import app.core.search_text; print('pypinyin' in sys.modules)"
        self.assertEqual(self._run(code), "False")

    def test_bootstrap_does_not_import_pypinyin_on_load(self):
        """整条装配链也不能把拼音依赖重新拖回启动路径。"""
        code = "import sys; import app.bootstrap; print('pypinyin' in sys.modules)"
        self.assertEqual(self._run(code), "False")


class TestSnippet(unittest.TestCase):
    def test_snippet_prefers_rarest_term(self):
        body = "流程" * 6 + "…" + "净化只出现一次"
        hits = make_search([Node(id=1, name="别的", type="note")], {1: body}).query("流程 净化")
        self.assertIn("净化只出现一次", hits[0]["snippet"])


if __name__ == "__main__":
    unittest.main()
