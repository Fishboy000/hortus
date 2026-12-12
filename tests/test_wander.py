"""随机漫游的单测。

回归重点是旧软件那六处判定的**具体症状**，而不只是"能抽出一个节点"：
正文判定换到 ContentRepo、加密用 is_encrypted、父子同选不重复计权、
候选池比历史还小时仍能漫游。每条用例对应 wander_service 文件头的一条修正。
"""

from __future__ import annotations

import random
import tempfile
import unittest
from pathlib import Path

from app.core.models import Node
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.data.wander_store import WanderStore
from app.errors import AppError
from app.core.wander import collect_candidates, pick_candidate
from app.services.wander_service import (
    NO_CANDIDATE, WanderLimits, WanderService,
)


class WanderFixture(unittest.TestCase):
    """一棵可预测的小树：

        1 根 ─┬─ 2 甲 ── 3 乙      (甲乙都有正文)
              ├─ 4 空              (无正文)
              ├─ 5 密              (有正文但加密)
              └─ 6 丙 ── 7 丁      (都有正文)
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.garden = root / "garden.json"
        self.contents = root / "node_contents.json"
        atomic_write(self.garden, {"nodes": [], "trash": []})
        atomic_write(self.contents, {})
        self.store = GardenStore(self.garden, self.contents)
        self.store.load()
        self.nodes = NodeRepo(self.store)
        self.texts = ContentRepo(self.store)
        self.cfg = root / "wander_config.json"

        self._add(1, "根", None, "根的正文")
        self._add(2, "甲", 1, "甲的正文")
        self._add(3, "乙", 2, "乙的正文")
        self._add(4, "空", 1, "")
        self._add(5, "密", 1, "密的正文")
        self.store.nodes[-1].is_encrypted = True     # 密：有正文但加密，漫游必须跳过
        self._add(6, "丙", 1, "丙的正文")
        self._add(7, "丁", 6, "丁的正文")
        self.store.persist_nodes()

    def tearDown(self):
        self.tmp.cleanup()

    def _add(self, nid, name, parent, body):
        self.store.nodes.append(Node(id=nid, name=name, parent_id=parent, type="note"))
        self.texts.save(nid, body)

    def svc(self, limit=10):
        return WanderService(self.nodes, self.texts, WanderStore(self.cfg),
                             WanderLimits(history=limit))

    def ids(self, result):
        return {n.id for n in result["items"]}


class TestCollect(WanderFixture):
    def test_all_scope_skips_empty_and_encrypted(self):
        result = collect_candidates(self.nodes.all(), self.texts.all_texts(), [])
        self.assertEqual(result["mode"], "all")
        # 4 无正文、5 加密，都不该进来
        self.assertEqual(self.ids(result), {1, 2, 3, 6, 7})
        self.assertEqual(result["skipped_empty"], 1)
        self.assertEqual(result["skipped_encrypted"], 1)
        self.assertEqual(result["total"], 7)

    def test_custom_scope_is_subtree_only(self):
        result = collect_candidates(self.nodes.all(), self.texts.all_texts(), [2])
        self.assertEqual(result["mode"], "custom")
        self.assertEqual(self.ids(result), {2, 3})       # 只有甲的子树
        self.assertEqual(result["in_scope"], 2)

    def test_parent_and_child_selected_count_once(self):
        """旧版 traverse 会把选中的父子各走一遍，同一篇被塞进候选两次、权重翻倍。"""
        both = collect_candidates(self.nodes.all(), self.texts.all_texts(), [2, 3, 6, 7])
        solo = collect_candidates(self.nodes.all(), self.texts.all_texts(), [2, 6])
        self.assertEqual(both["ids"] if "ids" in both else self.ids(both), self.ids(solo))
        self.assertEqual(self.ids(both), {2, 3, 6, 7})
        self.assertEqual(both["in_scope"], 4)

    def test_unknown_selected_id_is_ignored(self):
        result = collect_candidates(self.nodes.all(), self.texts.all_texts(), [999])
        self.assertEqual(result["in_scope"], 0)
        self.assertEqual(result["items"], [])

    def test_pathological_cycle_does_not_hang(self):
        """脏数据里 parent_id 成环时，迭代遍历必须自己收敛。"""
        self.store.nodes.append(Node(id=8, name="环A", parent_id=9, type="note"))
        self.store.nodes.append(Node(id=9, name="环B", parent_id=8, type="note"))
        self.texts.save(8, "x")
        self.texts.save(9, "y")
        result = collect_candidates(self.nodes.all(), self.texts.all_texts(), [8])
        self.assertEqual(self.ids(result), {8, 9})


class TestPick(unittest.TestCase):
    def nodes(self, *ids):
        return [Node(id=i, name=str(i), type="note") for i in ids]

    def test_avoids_recent(self):
        picked, excluded = pick_candidate(self.nodes(1, 2, 3), [1, 2], random.Random(0))
        self.assertEqual(excluded, 2)
        self.assertEqual(picked.id, 3)

    def test_pool_smaller_than_history_still_picks(self):
        """旧版这里会整体放弃排除，等于"刚看过的那篇立刻重来"；这里只排到剩 1 篇。"""
        pool = self.nodes(1, 2)
        picked, excluded = pick_candidate(pool, [1, 2, 3, 4, 5], random.Random(0))
        self.assertEqual(excluded, 1)
        self.assertEqual(picked.id, 2)               # 最旧的 2 被放回池里

    def test_single_candidate_always_picked(self):
        picked, excluded = pick_candidate(self.nodes(9), [9, 9, 9], random.Random(0))
        self.assertEqual((picked.id, excluded), (9, 0))

    def test_history_outside_pool_does_not_take_slots(self):
        # 历史里 90/91 不在池内，不该占用排除名额，1 仍然可以抽到
        picked, excluded = pick_candidate(self.nodes(1, 2, 3), [90, 91], random.Random(1))
        self.assertEqual(excluded, 0)
        self.assertIn(picked.id, (1, 2, 3))

    def test_empty_pool_raises(self):
        with self.assertRaises(AppError) as ctx:
            pick_candidate([], [])
        self.assertEqual(ctx.exception.code, NO_CANDIDATE)


class TestService(WanderFixture):
    def test_next_returns_node_and_records_history(self):
        svc = self.svc(limit=3)
        got = svc.next()
        self.assertIn(got["id"], {1, 2, 3, 6, 7})
        self.assertEqual(WanderStore(self.cfg).read()["history"][0].id, got["id"])

    def test_history_is_mru_without_duplicates(self):
        svc = self.svc(limit=3)
        svc.set_scope([7])                          # 丁是叶子，范围里只有它一个候选
        self.assertEqual(svc.next()["id"], 7)
        self.assertEqual(svc.next()["id"], 7)       # 单候选时也照样能漫游
        history = [e.id for e in WanderStore(self.cfg).read()["history"]]
        self.assertEqual(history.count(7), 1)       # 不许堆同一个 id

    def test_history_truncates_to_limit(self):
        svc = self.svc(limit=2)
        for _ in range(6):
            svc.next()
        self.assertEqual(len(WanderStore(self.cfg).read()["history"]), 2)

    def test_no_candidate_raises(self):
        svc = self.svc()
        svc.set_scope([4])                        # 空节点
        with self.assertRaises(AppError) as ctx:
            svc.next()
        self.assertEqual(ctx.exception.code, NO_CANDIDATE)
        self.assertIn("没有可漫游", ctx.exception.message)

    def test_scope_only_holds_existing_ids(self):
        svc = self.svc()
        data = svc.set_scope([2, 999, 3, 2])
        self.assertEqual(data["selected_ids"], [2, 3])     # 去重 + 丢弃不存在
        self.assertEqual([e.id for e in WanderStore(self.cfg).read()["scope"]], [2, 3])

    def test_scope_reports_counts(self):
        svc = self.svc()
        data = svc.set_scope([1])
        self.assertEqual(data["scope"], "custom")
        self.assertEqual(data["candidates"], 5)            # 除去空 4 与加密 5
        self.assertEqual(data["skipped_empty"], 1)
        self.assertEqual(data["skipped_encrypted"], 1)

    def test_clearing_scope_falls_back_to_whole_library(self):
        svc = self.svc()
        svc.set_scope([2])
        data = svc.set_scope([])
        self.assertEqual(data["scope"], "all")
        self.assertEqual(data["candidates"], 5)

    def test_scope_survives_reload(self):
        self.svc().set_scope([2, 6])
        self.assertEqual(self.svc().scope()["selected_ids"], [2, 6])
