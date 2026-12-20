"""归一化缓存：有界、可失效、不改变搜索口径。"""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from app.core import search_text as st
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

    def all_texts(self) -> dict:
        return self.texts

    def is_encrypted(self, node_id: int) -> bool:
        return False

    def get(self, node_id: int):
        return self.texts.get(node_id)


def make_search(nodes: list, texts: dict, store=None) -> SearchService:
    return SearchService(FakeNodes(nodes, store), FakeContents(texts))


class TestNormalizeCache(unittest.TestCase):
    def setUp(self):
        st.clear_normalize_cache()
        reset()

    def tearDown(self):
        st.clear_normalize_cache()
        reset()

    def test_cache_is_bounded_and_case_aware(self):
        lower = st.normalize("Ａlpha")
        upper = st.normalize("Ａlpha", case_sensitive=True)
        self.assertEqual(lower, "alpha")
        self.assertEqual(upper, "Alpha")
        self.assertEqual(st.normalize.cache_info().maxsize, st.NORMALIZE_CACHE_MAX)
        self.assertLessEqual(st.normalize.cache_info().currsize, st.NORMALIZE_CACHE_MAX)

    def test_repeated_search_hits_cache_without_changing_results(self):
        nodes = [Node(id=1, name="净化流程", type="note"),
                 Node(id=2, name="别的", type="note")]
        texts = {1: "超滤膜与活性炭", 2: "不相干"}
        svc = make_search(nodes, texts)
        first = [(h["id"], h["matched_in"]) for h in svc.query("净化")]
        second = [(h["id"], h["matched_in"]) for h in svc.query("净化")]
        self.assertEqual(first, second)
        self.assertGreater(st.normalize.cache_info().hits, 0)

    def test_clear_drops_cached_text(self):
        st.normalize("一段正文明文")
        self.assertGreater(st.normalize.cache_info().currsize, 0)
        st.clear_normalize_cache()
        self.assertEqual(st.normalize.cache_info().currsize, 0)

    def test_node_update_event_clears_cache(self):
        store = SimpleNamespace(on_reload=None)
        svc = make_search([Node(id=1, name="净化", type="note")], {1: "正文"}, store)
        svc.query("净化")
        self.assertGreater(st.normalize.cache_info().currsize, 0)
        self.assertTrue(getattr(store, "_search_cache_wired", False))
        emit("node:updated", {"id": 1})
        self.assertEqual(st.normalize.cache_info().currsize, 0)

    def test_reload_keeps_previous_hook_and_clears_cache(self):
        called = []
        store = SimpleNamespace(on_reload=lambda: called.append("previous"))
        svc = make_search([Node(id=1, name="净化", type="note")], {1: "正文"}, store)
        svc.query("净化")
        store.on_reload()
        self.assertEqual(called, ["previous"])
        self.assertEqual(st.normalize.cache_info().currsize, 0)


if __name__ == "__main__":
    unittest.main()
