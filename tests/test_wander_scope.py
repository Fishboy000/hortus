"""漫游配置 v2 的语义测试：指纹校验、自愈、删除钩子、v1 迁移。

与 `test_wander.py`（选点逻辑）和 `test_wander_edges.py`（脏数据/规模）分开，因为这里
测的是**配置本身会不会腐坏**：id 被复用、节点改名、整库被备份覆盖、用户清空范围。

背景（都实测过）：`next_id = max(id)+1`，删掉一篇笔记后新笔记会拿到同一个 id；从回收站
恢复撞号时 `assign_ids` 会整批重编号。所以 `selected_node_ids` 里的数字**不能当身份**，
v2 改存 `created_at` 当指纹。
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
from app.core.wander import DROP_MISSING, DROP_REUSED
from app.services.wander_service import (
    NO_CANDIDATE, WanderLimits, WanderService,
)


class ScopeLib:
    """只提供本文件要用的最小库：建节点、读写配置、看落盘结果。"""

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

    # ---- 造数据 ----
    def add(self, nodes):
        self.store.nodes.extend(nodes)
        self.texts.save_many({n.id: f"{n.name} 的正文" for n in nodes})
        self.store.persist_nodes()
        return self

    def rename(self, node_id, name):
        for n in self.store.nodes:
            if n.id == node_id:
                n.name = name
        self.store.persist_nodes()

    def replace_all(self, nodes):
        """模拟「恢复备份 / 导入」：整库节点集合换血，不经过任何删除事件。"""
        self.store.raw["nodes"] = [n.to_dict() for n in nodes]
        self.store.invalidate()

    def write_cfg(self, payload: dict):
        self.cfg.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    # ---- 看结果 ----
    def cfg_json(self) -> dict:
        return json.loads(self.cfg.read_text(encoding="utf-8"))

    def saved(self):
        """落盘后的 v2 真身：(范围 id 列表, 历史 id 列表)。"""
        data = WanderStore(self.cfg).read()
        return [e.id for e in data["scope"]], [e.id for e in data["history"]]

    def close(self):
        self.tmp.cleanup()


def node(nid, name, created="", parent=None):
    return Node(id=nid, name=name, created_at=created, parent_id=parent, type="note")


class TestMigration(unittest.TestCase):
    """v1（纯 id 列表）读进来要自动升级，且顺手清掉已经不存在的 id。"""

    def setUp(self):
        self.lib = ScopeLib()

    def tearDown(self):
        self.lib.close()

    def test_v1_upgrades_to_v2_with_fingerprints(self):
        self.lib.add([node(1, "甲", "2026-01-01"), node(2, "乙", "2026-01-02")])
        self.lib.write_cfg({"selected_node_ids": [1, "x", 2.0, 2], "wander_history": [2]})

        data = self.lib.wander.scope()
        self.assertEqual(data["selected_ids"], [1, 2])        # "x" 丢、2.0 与 2 去重
        raw = self.lib.cfg_json()
        self.assertEqual(raw["version"], 2)
        self.assertEqual([e["id"] for e in raw["scope_items"]], [1, 2])
        self.assertEqual(raw["scope_items"][0]["created_at"], "2026-01-01")
        self.assertEqual(raw["scope_items"][1]["name"], "乙")
        # 镜像键同步写，旧版软件 / 外部工具仍能读
        self.assertEqual(raw["selected_node_ids"], [1, 2])
        self.assertEqual(raw["wander_history"], [2])

    def test_v1_drops_ids_that_no_longer_exist(self):
        self.lib.add([node(1, "甲", "A"), node(2, "乙", "B")])
        self.lib.write_cfg({"selected_node_ids": [1, 99, 2]})

        data = self.lib.wander.scope()
        self.assertEqual(data["selected_ids"], [1, 2])
        self.assertEqual([d["id"] for d in data["dropped"]], [99])
        self.assertEqual(data["dropped"][0]["reason"], DROP_MISSING)
        self.assertEqual(self.lib.saved()[0], [1, 2])

    def test_empty_v2_list_does_not_fall_back_to_mirror(self):
        """用户清空范围后必须真的回全库；镜像里残留的旧 id 不许把它复活。"""
        self.lib.add([node(1, "甲", "A"), node(2, "乙", "B")])
        self.lib.write_cfg({"version": 2, "scope_items": [], "history_items": [],
                            "selected_node_ids": [1, 2]})
        data = self.lib.wander.scope()
        self.assertEqual((data["scope"], data["selected_total"]), ("all", 0))
        self.assertEqual(data["candidates"], 2)

    def test_broken_entries_are_cleaned(self):
        self.lib.add([node(1, "甲", "A")])
        self.lib.write_cfg({"version": 2,
                            "scope_items": [{"id": 1, "name": "甲"},
                                            {"id": "x"}, {"name": "无 id"},
                                            {"id": True}, "垃圾", None],
                            "history_items": [{"id": 1}]})
        self.assertEqual(self.lib.wander.scope()["selected_ids"], [1])


class TestFingerprint(unittest.TestCase):
    """created_at 指纹：改名要保住起点，id 换主人要识别出来。"""

    def setUp(self):
        self.lib = ScopeLib()

    def tearDown(self):
        self.lib.close()

    def test_rename_keeps_scope(self):
        self.lib.add([node(1, "旧名", "2026-01-01"), node(2, "乙", "2026-01-02")])
        self.lib.wander.set_scope([1])
        self.lib.rename(1, "新名")

        data = self.lib.wander.scope()
        self.assertEqual(data["selected_ids"], [1])            # 改名不该让起点消失
        self.assertEqual(data["selected"][0]["name"], "新名")
        self.assertEqual(data["dropped"], [])
        # 无名同 id 时以当前名为准，配置里也跟上
        self.assertEqual(self.lib.cfg_json()["scope_items"][0]["name"], "新名")

    def test_id_reused_by_another_note_is_dropped(self):
        """删掉甲、新建的笔记拿到 id=1、再把旧的从回收站恢复（被重编号成 9）。

        配置里仍是 [1] —— 它现在指向「新人」。没有指纹就会静默漫游到别人家。
        """
        self.lib.add([node(1, "甲", "2026-01-01"), node(2, "乙", "2026-01-02")])
        self.lib.wander.set_scope([1, 2])

        self.lib.replace_all([node(1, "新人", "2026-09-09"),
                              node(2, "乙", "2026-01-02")])   # 同一个 id，另一个节点

        data = self.lib.wander.scope()
        self.assertEqual(data["selected_ids"], [2])            # 冒名顶替的被剔掉
        self.assertEqual(data["dropped"][0]["id"], 1)
        self.assertEqual(data["dropped"][0]["reason"], DROP_REUSED)
        self.assertEqual(data["dropped"][0]["name"], "甲")     # 报的是原来的名字
        self.assertEqual(self.lib.saved()[0], [2])

    def test_missing_created_at_does_not_false_positive(self):
        """当前库 21.5% 的节点没有 created_at，只能按 id 认，不能误杀。"""
        self.lib.add([node(1, "无时间", ""), node(2, "乙", "2026-01-02")])
        self.lib.wander.set_scope([1, 2])
        data = self.lib.wander.scope()
        self.assertEqual(data["selected_ids"], [1, 2])
        self.assertEqual(data["dropped"], [])

    def test_same_created_at_different_name_is_kept(self):
        """指纹相同就是同一篇，名字变了也只是改名（不判 reused）。"""
        self.lib.add([node(1, "甲", "SAME"), node(2, "乙", "B")])
        self.lib.wander.set_scope([1, 2])
        self.lib.rename(1, "甲改")
        self.assertEqual(self.lib.wander.scope()["selected_ids"], [1, 2])


class TestWipeGuard(unittest.TestCase):
    """起点全失效时不许静默退化成整库漫游。"""

    def setUp(self):
        self.lib = ScopeLib()

    def tearDown(self):
        self.lib.close()

    def test_all_dead_keeps_config_and_refuses_to_wander(self):
        self.lib.add([node(1, "甲", "A")])
        self.lib.write_cfg({"selected_node_ids": [777]})

        data = self.lib.wander.scope()
        self.assertEqual(data["selected_ids"], [777])          # 现场保留，能在设置页看到
        self.assertEqual(data["selected"][0]["missing"], True)
        self.assertEqual(data["dropped"][0]["reason"], DROP_MISSING)
        self.assertTrue(data["dropped"][0]["kept"])            # 认出来了但没删
        with self.assertRaises(AppError) as ctx:
            self.lib.wander.next()
        self.assertEqual(ctx.exception.code, NO_CANDIDATE)
        self.assertIn("都已失效", ctx.exception.message)
        self.assertEqual(self.lib.saved()[0], [777])           # 没有被清空

    def test_all_reused_also_refuses_and_zeroes_stats(self):
        """id 还在、但已经不是原来那篇：不能拿它展开子树，否则就是"错指"。"""
        self.lib.add([node(1, "甲", "A")])
        self.lib.wander.set_scope([1])
        self.lib.replace_all([node(1, "冒名", "B")])

        data = self.lib.wander.scope()
        self.assertEqual(data["selected_ids"], [1])
        self.assertTrue(data["stale"])
        self.assertEqual((data["in_scope"], data["candidates"]), (0, 0))
        with self.assertRaises(AppError) as ctx:
            self.lib.wander.next()
        self.assertIn("都已失效", ctx.exception.message)

    def test_partial_death_is_cleaned_and_wander_still_works(self):
        self.lib.add([node(1, "甲", "A"), node(2, "乙", "B")])
        self.lib.wander.set_scope([1, 2])
        self.lib.replace_all([node(2, "乙", "B")])

        data = self.lib.wander.scope()
        self.assertEqual(data["selected_ids"], [2])
        self.assertEqual(data["scope"], "custom")
        self.assertNotIn("kept", data["dropped"][0])           # 部分失效是真删了
        self.assertEqual(self.lib.wander.next()["id"], 2)
        self.assertEqual(self.lib.saved()[0], [2])

    def test_whole_library_replaced_by_backup(self):
        """恢复旧备份 = 整库换血，没有任何事件；靠读取校验兜住其中还能对上的部分。"""
        self.lib.add([node(1, "甲", "A"), node(2, "乙", "B"), node(3, "丙", "C")])
        self.lib.wander.set_scope([1, 2, 3])
        # 备份里只有 3（created_at 一致）与一个新建的 4
        self.lib.replace_all([node(3, "丙", "C"), node(4, "丁", "D")])

        data = self.lib.wander.scope()
        self.assertEqual(data["selected_ids"], [3])
        self.assertEqual([d["id"] for d in data["dropped"]], [1, 2])
        self.assertEqual(self.lib.saved()[0], [3])


if __name__ == "__main__":
    unittest.main()
