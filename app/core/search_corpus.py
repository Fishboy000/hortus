"""搜索语料快照：预归一化正文的构建、复用与失效。

只缓存“数据版本内可复用”的字符串，不改变命中口径；命中判定仍在
`search_text.py`。真实 GardenStore 才启用，测试假库走即时路径。
"""
from __future__ import annotations

import threading
from typing import NamedTuple

from app.core import search_text as st


class CorpusEntry(NamedTuple):
    """一次数据版本内可复用的节点快照；正文仍是原始串，供片段截取。"""
    node: object
    body: str
    name_norm: str
    hay_norm: str


def ensure_lock(store) -> None:
    """真实库第一次接线时建语料锁；锁挂在 store 上，多个搜索服务共用。"""
    if store is not None and not hasattr(store, "_search_corpus_lock"):
        store._search_corpus_lock = threading.Lock()


def entries(store, nodes: list, load_texts, case_sensitive: bool
            ) -> tuple[CorpusEntry, ...] | None:
    """取当前语料；大小写敏感或测试假库返回 None，走即时扫描。"""
    if case_sensitive or store is None or not hasattr(store, "garden_path"):
        return None
    lock = getattr(store, "_search_corpus_lock", None)
    if lock is None:
        return None
    with lock:
        cached = getattr(store, "_search_corpus", None)
        if cached is not None:
            return cached
        texts = load_texts()
        corpus = tuple(
            CorpusEntry(node, body, *st.prepare(node.name, body))
            for node in nodes
            for body in (texts.get(node.id, ""),)
        )
        store._search_corpus = corpus
        return corpus


def drop(store) -> None:
    """节点变更 / 换库 / 锁屏时丢弃；与构建共用锁，避免重建后被旧线程写回。"""
    if store is None:
        return
    lock = getattr(store, "_search_corpus_lock", None)
    if lock is None:
        store._search_corpus = None
        return
    with lock:
        store._search_corpus = None


def replace_entry(store, node_id: int, node, body: str) -> None:
    """单节点保存时只替换一条；语料尚未建立或已失效则什么都不做。"""
    lock = getattr(store, "_search_corpus_lock", None)
    if lock is None:
        store._search_corpus = None
        return
    with lock:
        corpus = getattr(store, "_search_corpus", None)
        if corpus is None:
            return
        entry = CorpusEntry(node, body, *st.prepare(node.name, body))
        store._search_corpus = tuple(
            entry if item.node.id == node_id else item for item in corpus)


def hit_dto(node, body: str, found: tuple[int, str, str],
            snippet_opts: tuple[int, bool] = (80, False)) -> dict:
    """把 `judge` 的原始结果拼成对外的搜索条目。"""
    score, where, needle = found
    snippet_len, case_sensitive = snippet_opts
    snippet = "" if where == "name" else make_snippet(
        body, needle, snippet_len, case_sensitive)
    return {
        "id": node.id, "name": node.name, "type": node.type,
        "tags": list(node.tags), "matched_in": where,
        "snippet": snippet, "score": 2 if where == "name" else 1,
        "_rank": score,
    }


def hit_prepared(entry: CorpusEntry, terms: tuple[str, ...],
                 snippet_len: int) -> dict | None:
    """在预归一化语料上判定；不重复 normalize 名称与正文。"""
    found = st.judge_prepared(entry.name_norm, entry.hay_norm, terms)
    if found is None:
        return None
    return hit_dto(entry.node, entry.body, found, (snippet_len, False))


def make_snippet(text: str, needle: str, length: int = 80,
                 case_sensitive: bool = False) -> str:
    """取命中位置前后一段，压掉换行；命中口径与语料路径共用。"""
    if not text:
        return ""
    pos = (text if case_sensitive else text.lower()).find(needle)
    if pos < 0:
        return text[:length].replace("\n", " ")
    half = max(0, (length - len(needle)) // 2)
    start = max(0, pos - half)
    end = min(len(text), pos + len(needle) + half)
    body = text[start:end].replace("\n", " ").strip()
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return f"{prefix}{body}{suffix}"
