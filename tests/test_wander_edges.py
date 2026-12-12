"""随机漫游的**边界**用例（与 test_wander.py 的正例分开，两边都别越 300 行红线）。

这些不是"功能该怎样"，而是"脏数据和极端规模下会不会炸"：坏配置、脏 id、空库、
2000 层深链、自环、富余范围行数上限、全角空格正文、幽灵范围文案、两万字名字。
"""

from __future__ import annotations

import json
import random
import tempfile
import unittest
from pathlib import Path

from app.core.models import Node
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.data.wander_store import WanderStore, as_ids
from app.errors import AppError
from app.core.wander import collect_candidates
from app.services.wander_service import (
    NO_CANDIDATE, WanderLimits, WanderService,
)


class Library:
    """边界用例的临时库。

    只提供批量写法：`ContentRepo.save` 是逐条全量写盘，几千节点时会变成 O(n²) 的
    测试自伤（实测 5000 节点逐条存跑不完），`save_many` 只落一次盘。
    """

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.garden = root / "garden.json"
        self.contents = root / "node_contents.json"
        self.cfg = root / "wander_config.json"
        atomic_write(self.garden, {"nodes": [], "trash": []})
        atomic_write(self.contents, {})
        self.store = GardenStore(self.garden, self.contents)
        self.store.load()
        self.nodes = NodeRepo(self.store)
        self.texts = ContentRepo(self.store)

    def add(self, nodes, texts=None):
        self.store.nodes.extend(nodes)
        bodies = texts or {}
        self.texts.save_many({n.id: bodies.get(n.id, f"{n.name or n.id} 的正文") for n in nodes})
        self.store.persist_nodes()
        return self

    def svc(self, history=10, rows=50, seed=0):
        svc = WanderService(self.nodes, self.texts, WanderStore(self.cfg),
                            WanderLimits(history=history, scope_rows=rows))
        svc._rng = random.Random(seed)
        return svc

    def close(self):
        self.tmp.cleanup()


class TestBoundary(unittest.TestCase):
    """把功能往死里推：坏配置、脏 id、空库、深链、成环、巨量范围、极端正文。"""

    def setUp(self):
        self.lib = Library()

    def tearDown(self):
        self.lib.close()

    def test_dirty_id_shapes_are_cleaned(self):
        # 68.9 必须丢：截断成 68 会静默指向另一篇笔记
        self.assertEqual(as_ids([68.9, 68.0, "68", True, None, {}, [], "x", 3, 3]), [68, 3])
        self.assertEqual(as_ids("68"), [])             # 顶层不是列表
        self.assertEqual(as_ids([-1, 10 ** 20]), [-1, 10 ** 20])

    def test_empty_library_says_no_candidate(self):
        svc = self.lib.svc()
        self.assertEqual(svc.scope()["total"], 0)
        with self.assertRaises(AppError) as ctx:
            svc.next()
        self.assertEqual(ctx.exception.code, NO_CANDIDATE)

    def test_broken_config_falls_back_to_whole_library(self):
        self.lib.add([Node(id=i, name=f"n{i}", type="note") for i in (1, 2, 3)])
        for text in ("", "{", "[1, 2]", '"x"', "null", '{"selected_node_ids": "1"}'):
            self.lib.cfg.write_text(text, encoding="utf-8")
            data = self.lib.svc().scope()
            self.assertEqual((data["scope"], data["candidates"]), ("all", 3), repr(text))

    def test_unknown_config_keys_survive_write(self):
        self.lib.add([Node(id=1, name="甲", type="note")])
        self.lib.cfg.write_text(json.dumps({"selected_node_ids": [1], "x_future": {"a": 1}}),
                                encoding="utf-8")
        self.lib.svc().next()
        raw = json.loads(self.lib.cfg.read_text(encoding="utf-8"))
        self.assertEqual(raw["x_future"], {"a": 1})    # 未来版本的键不许被写没
        self.assertEqual(raw["wander_history"], [1])

    def test_deep_chain_two_thousand_levels(self):
        depth = 2000
        self.lib.add([Node(id=i, name=f"d{i}", parent_id=i - 1 if i > 1 else None, type="note")
                      for i in range(1, depth + 1)])
        result = collect_candidates(self.lib.nodes.all(), self.lib.texts.all_texts(), [1])
        self.assertEqual(result["in_scope"], depth)
        self.assertEqual(len(result["items"]), depth)
        self.assertEqual(self.lib.svc().next()["scope"], "all")

    def test_self_parent_node_is_walkable(self):
        self.lib.add([Node(id=1, name="我", parent_id=1, type="note")])
        self.assertEqual(self.lib.svc().next()["id"], 1)

    def test_scope_rows_are_capped(self):
        """配置里被塞进几千个 id 时，不能把几千行原样怼给前端。"""
        self.lib.add([Node(id=i, name=f"n{i}", type="note") for i in range(1, 121)])
        data = self.lib.svc(rows=50).set_scope(list(range(1, 121)))
        self.assertEqual(len(data["selected"]), 50)
        self.assertEqual(data["selected_total"], 120)
        self.assertEqual(len(data["selected_ids"]), 120)      # 全量 id 仍要给，供保存时算差集

    def test_fullwidth_space_body_counts_as_empty(self):
        self.lib.add([Node(id=1, name="甲", type="note")], texts={1: "\u3000\u3000"})
        data = self.lib.svc().scope()
        self.assertEqual((data["candidates"], data["skipped_empty"]), (0, 1))

    def test_ghost_scope_explains_itself(self):
        self.lib.add([Node(id=1, name="实", type="note")])
        self.lib.cfg.write_text(json.dumps({"selected_node_ids": [777]}), encoding="utf-8")
        with self.assertRaises(AppError) as ctx:
            self.lib.svc().next()
        self.assertIn("都已失效", ctx.exception.message)

    def test_extreme_name_and_body_lengths(self):
        name = "超" * 20000
        self.lib.add([Node(id=1, name=name, type="note")], texts={1: "x" * 200000})
        got = self.lib.svc().next()
        self.assertEqual((got["id"], len(got["name"])), (1, 20000))
