"""漫游配置的钩子与幂等：删除事件、自愈的写盘次数、历史指纹。

配置本身的语义（v1 迁移、created_at 指纹、起点全失效时的保护）在
`tests/test_wander_scope.py`；选点逻辑在 `tests/test_wander.py`。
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
from app.data.wander_store import WanderStore
from app.services.wander_service import WanderLimits, WanderService


class HookLib:
    """建库 + 读写配置 + 模拟「整库被备份覆盖」。"""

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
        self.wander = WanderService(self.nodes, self.texts,
                                    WanderStore(self.cfg), WanderLimits(10, 50))
        self.wander._rng = random.Random(0)

    def add(self, nodes):
        self.store.nodes.extend(nodes)
        self.texts.save_many({n.id: f"{n.name} 的正文" for n in nodes})
        self.store.persist_nodes()
        return self

    def replace_all(self, nodes):
        """整库节点集合换血，不经过任何删除事件（等价于恢复旧备份）。"""
        self.store.raw["nodes"] = [n.to_dict() for n in nodes]
        self.store.invalidate()

    def write_cfg(self, payload: dict):
        self.cfg.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def cfg_json(self) -> dict:
        return json.loads(self.cfg.read_text(encoding="utf-8"))

    def saved(self):
        data = WanderStore(self.cfg).read()
        return [e.id for e in data["scope"]], [e.id for e in data["history"]]

    def close(self):
        self.tmp.cleanup()


def node(nid, name, created="", parent=None):
    return Node(id=nid, name=name, created_at=created, parent_id=parent, type="note")


class TestDeleteHook(unittest.TestCase):
    """`node:deleted` 钩子：删完立刻清，不等下次读。"""

    def setUp(self):
        self.lib = HookLib()

    def tearDown(self):
        self.lib.close()

    def test_deleted_node_leaves_scope_and_history_immediately(self):
        self.lib.add([node(1, "甲", "A"), node(2, "乙", "B"), node(3, "丙", "C")])
        self.lib.wander.set_scope([1, 2, 3])
        self.lib.wander.next()                                # 写一条历史
        hist_id = self.lib.saved()[1][0]

        self.lib.replace_all([n for n in self.lib.store.nodes if n.id != hist_id])
        self.lib.wander.on_nodes_deleted({"id": hist_id, "removed": [hist_id]})

        scope_ids, history_ids = self.lib.saved()
        self.assertNotIn(hist_id, scope_ids)
        self.assertNotIn(hist_id, history_ids)

    def test_whole_subtree_is_removed(self):
        self.lib.add([node(1, "甲", "A"), node(2, "子", "B", parent=1)])
        self.lib.wander.set_scope([1, 2])
        self.lib.wander.on_nodes_deleted({"id": 1, "removed": [1, 2]})
        self.assertEqual(self.lib.saved()[0], [])

    def test_unrelated_delete_writes_nothing(self):
        self.lib.add([node(1, "甲", "A"), node(2, "乙", "B")])
        self.lib.wander.set_scope([1])
        before = self.lib.cfg.stat().st_mtime_ns
        self.lib.wander.on_nodes_deleted({"id": 2, "removed": [2]})
        self.assertEqual(self.lib.cfg.stat().st_mtime_ns, before)

    def test_malformed_payload_is_ignored(self):
        self.lib.add([node(1, "甲", "A")])
        self.lib.wander.set_scope([1])
        for payload in ({}, {"removed": None}, {"removed": "x"}, {"removed": [True]}):
            self.lib.wander.on_nodes_deleted(payload)
        self.assertEqual(self.lib.saved()[0], [1])


class TestIdempotent(unittest.TestCase):
    """自愈不许变成"每次打开设置页都写盘"。"""

    def setUp(self):
        self.lib = HookLib()

    def tearDown(self):
        self.lib.close()

    def test_second_read_writes_nothing(self):
        self.lib.add([node(1, "甲", "A"), node(2, "乙", "B")])
        self.lib.write_cfg({"selected_node_ids": [1, 2]})     # 触发一次迁移写盘
        self.lib.wander.scope()

        writes = []
        store = self.lib.wander._store
        original = store.write
        store.write = lambda *a, **k: (writes.append(1), original(*a, **k))[1]
        try:
            first = self.lib.wander.scope()
            second = self.lib.wander.scope()
        finally:
            store.write = original
        self.assertEqual((first["dropped"], second["dropped"]), ([], []))
        self.assertEqual(writes, [])

    def test_dropped_reported_once(self):
        self.lib.add([node(1, "甲", "A"), node(2, "乙", "B")])
        self.lib.write_cfg({"selected_node_ids": [1, 2, 404]})
        self.assertEqual(len(self.lib.wander.scope()["dropped"]), 1)
        self.assertEqual(self.lib.wander.scope()["dropped"], [])

    def test_unknown_keys_survive_upgrade(self):
        self.lib.add([node(1, "甲", "A")])
        self.lib.write_cfg({"selected_node_ids": [1], "x_future": {"a": 1},
                            "version": 1})
        self.lib.wander.scope()
        self.assertEqual(self.lib.cfg_json()["x_future"], {"a": 1})


class TestHistoryFingerprint(unittest.TestCase):
    """历史也带指纹：id 换主人后不能把新笔记错误排除。"""

    def setUp(self):
        self.lib = HookLib()

    def tearDown(self):
        self.lib.close()

    def test_history_drops_reused_id(self):
        self.lib.add([node(1, "甲", "A"), node(2, "乙", "B")])
        self.lib.wander.set_scope([1, 2])
        self.lib.wander.next()
        first = self.lib.saved()[1][0]

        keep = [n for n in self.lib.store.nodes if n.id != first]
        self.lib.replace_all(keep + [node(first, "新人", "NEW")])

        self.assertEqual(self.lib.saved()[1], [first])        # 还没读，先看落盘的旧值
        self.lib.wander.scope()
        self.assertEqual(self.lib.saved()[1], [])             # 读完就被剔掉

    def test_history_respects_limit(self):
        self.lib.add([node(i, f"n{i}", f"T{i}") for i in range(1, 6)])
        self.lib.wander._limit = 2
        for _ in range(5):
            self.lib.wander.next()
        self.assertEqual(len(self.lib.saved()[1]), 2)


if __name__ == "__main__":
    unittest.main()
