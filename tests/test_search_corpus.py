"""预归一化语料：结果等价、复用、失效与大小写逃生门。"""
from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace

from app.core import search_text as st
from app.core import search_corpus as sc
from app.core.models import Node
from app.events import emit, reset
from app.services.search_service import SearchService


class FakeNodes:
    def __init__(self, nodes: list, store=None):
        self.nodes = nodes
        self.store = store

    def all(self) -> list:
        return self.nodes


class FakeContents:
    def __init__(self, texts: dict):
        self.texts = texts
        self.encrypted: set[int] = set()

    def all_texts(self) -> dict:
        return self.texts

    def get(self, node_id: int) -> str:
        return self.texts.get(node_id, "")

    def is_encrypted(self, node_id: int) -> bool:
        return node_id in self.encrypted


def make_service(nodes: list, texts: dict):
    store = SimpleNamespace(on_reload=None, garden_path=Path("garden.json"))
    return SearchService(FakeNodes(nodes, store), FakeContents(texts)), store


class TestPreparedJudge(unittest.TestCase):
    def test_prepared_matches_raw_judge(self):
        cases = [
            ("净化流程", "超滤膜与活性炭，净化流程说明", ("净化",)),
            ("净化流程", "超滤膜与活性炭，净化流程说明", ("净化", "流程")),
            ("Alpha 笔记", "alpha body 2026", ("alpha",)),
            ("全角 Ａ", "正文ＡＢＣ", ("ａ",)),
            ("", "只有正文", ("正文",)),
            ("名字", "", ("名字",)),
            ("名字", "无", ("不存在",)),
        ]
        for name, body, terms in cases:
            with self.subTest(name=name, body=body, terms=terms):
                self.assertEqual(
                    st.judge(name, body, terms),
                    st.judge_prepared(*st.prepare(name, body), terms),
                )

    def test_case_sensitive_still_works(self):
        name, body, terms = "Alpha", "BODY alpha", ("Alpha",)
        self.assertEqual(
            st.judge(name, body, terms, case_sensitive=True),
            st.judge_prepared(
                st.normalize(name, case_sensitive=True),
                st.normalize(name + "\n" + body, case_sensitive=True),
                terms,
            ),
        )


class TestSearchCorpus(unittest.TestCase):
    def setUp(self):
        st.clear_normalize_cache()
        reset()

    def tearDown(self):
        st.clear_normalize_cache()
        reset()

    def test_prewarm_builds_corpus_before_first_query(self):
        nodes = [Node(id=1, name="净化流程", type="note")]
        svc, store = make_service(nodes, {1: "超滤膜与活性炭"})
        svc.prewarm()
        self.assertIsNotNone(store._search_corpus)
        self.assertEqual([h["id"] for h in svc.query("净化", 8)], [1])

    def test_prewarm_failure_is_swallowed(self):
        nodes = [Node(id=1, name="净化流程", type="note")]
        svc, _store = make_service(nodes, {1: "正文"})
        original = sc.entries

        def boom(*args, **kwargs):
            raise OSError("坏语料")

        sc.entries = boom
        try:
            svc.prewarm()                    # 不抛，query 仍可走 fallback
        finally:
            sc.entries = original
        self.assertEqual([h["id"] for h in svc.query("净化", 8)], [1])

    def test_corpus_is_reused_and_results_match_fallback(self):
        nodes = [Node(id=1, name="净化流程", type="note"),
                 Node(id=2, name="别的", type="note")]
        texts = {1: "超滤膜与活性炭", 2: "不相干"}
        svc, store = make_service(nodes, texts)
        first = [(h["id"], h["matched_in"], h.get("snippet"))
                 for h in svc.query("净化", 8)]
        self.assertIsNotNone(store._search_corpus)
        self.assertEqual(len(store._search_corpus), 2)
        self.assertEqual(first, [(h["id"], h["matched_in"], h.get("snippet"))
                                 for h in svc.query("净化", 8)])

        original = sc.entries
        sc.entries = lambda *args, **kwargs: None
        try:
            fallback = [(h["id"], h["matched_in"], h.get("snippet"))
                        for h in svc.query("净化", 8)]
        finally:
            sc.entries = original
        self.assertEqual(first, fallback)

    def test_update_event_refreshes_entry_with_new_body(self):
        nodes = [Node(id=1, name="净化流程", type="note")]
        texts = {1: "旧正文"}
        svc, store = make_service(nodes, texts)
        self.assertFalse(svc.query("新正文", 8))
        self.assertIsNotNone(store._search_corpus)
        texts[1] = "新正文"
        emit("node:updated", {"id": 1})
        self.assertIsNotNone(store._search_corpus)
        hits = svc.query("新正文", 8)
        self.assertEqual([h["id"] for h in hits], [1])
        self.assertIsNotNone(store._search_corpus)

    def test_encrypted_body_is_not_put_into_corpus(self):
        nodes = [Node(id=1, name="加密", type="note", is_encrypted=True)]
        texts = {1: "密文正文"}
        svc, store = make_service(nodes, texts)
        svc.contents.encrypted.add(1)
        svc.query("加密", 8)                       # 先建语料
        texts[1] = "新密文"
        emit("node:updated", {"id": 1})
        self.assertFalse(svc.query("新密文", 8))

    def test_case_sensitive_query_bypasses_corpus(self):
        nodes = [Node(id=1, name="Alpha", type="note")]
        svc, store = make_service(nodes, {1: "alpha"})
        hits = svc.query("Alpha", 8, case_sensitive=True)
        self.assertEqual([h["id"] for h in hits], [1])
        self.assertIsNone(store._search_corpus)

    def test_reload_clears_corpus_and_keeps_previous_hook(self):
        called = []
        store = SimpleNamespace(on_reload=lambda: called.append("previous"),
                                garden_path=Path("garden.json"))
        svc = SearchService(FakeNodes([Node(id=1, name="净化", type="note")],
                                      store), FakeContents({1: "正文"}))
        svc.query("净化", 8)
        self.assertIsNotNone(store._search_corpus)
        store.on_reload()
        self.assertEqual(called, ["previous"])
        self.assertIsNone(store._search_corpus)


if __name__ == "__main__":
    unittest.main()
