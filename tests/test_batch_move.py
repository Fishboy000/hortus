"""批量用例：一次落盘、反链归一、顺序保持、环拒绝。

单独成文件同 test_move_index.py 的理由：test_services.py 已顶在 300 行红线上。
setUp 与那边的 BaseCase 同构，但刻意不跨文件 import——跨文件会让同一个测试类被
discover 与 -m 两种跑法各加载一次。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.services.node_batch_service import NodeBatchService
from app.services.node_service import NodeService


class BatchCase(unittest.TestCase):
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
        self.nodes = NodeService(self.node_repo, self.content_repo)
        self.batch = NodeBatchService(self.node_repo, self.content_repo)

    def tearDown(self):
        self.tmp.cleanup()

    def children_ids(self, parent_id) -> list:
        """按显示顺序（sort_key）取子节点 id，与前端看到的是同一份口径。"""
        return [n.id for n in self.node_repo.children_of(parent_id)]

    def count_persist(self):
        """接管 persist_nodes 数次数：批量端点的全部价值就在「一次写盘」，得能验。"""
        hits = []
        original = self.store.persist_nodes

        def spy():
            hits.append(1)
            original()

        self.store.persist_nodes = spy
        return hits

    def make(self, name, parent_id, kind="note"):
        return self.nodes.create_node(name, parent_id, kind)["id"]


class TestMoveMany(BatchCase):
    def test_moves_block_keeping_display_order(self):
        root = self.make("根", None, "folder")
        a, b, c = (self.make(n, root) for n in ("A", "B", "C"))
        dst = self.make("目标", None, "folder")
        d1 = self.make("d1", dst)

        self.batch.move_nodes([c, a], dst, 0)          # 故意倒着传
        self.assertEqual(self.children_ids(dst), [a, c, d1])   # 仍按原显示先后
        self.assertEqual(self.children_ids(root), [b])

    def test_members_already_in_target_are_not_duplicated(self):
        """本就在目标处的成员若没先摘掉，会被 insert_ordered 二次插入成两行同 id。

        index 口径是「新父级的显示序列，不含被拖的成员」：a、b 摘掉后只剩 [c]，
        插到第 0 位就是 [a, b, c]；插到第 1 位才是 [c, a, b]。
        """
        root = self.make("根", None, "folder")
        a, b, c = (self.make(n, root) for n in ("A", "B", "C"))

        self.batch.move_nodes([a, b], root, 0)
        self.assertEqual(self.children_ids(root), [a, b, c])
        self.batch.move_nodes([a, b], root, 1)
        self.assertEqual(self.children_ids(root), [c, a, b])

    def test_without_index_appends_to_end(self):
        root = self.make("根", None, "folder")
        a = self.make("A", root)
        b = self.make("B", root)
        self.batch.move_nodes([a], root)
        self.assertEqual(self.children_ids(root), [b, a])

    def test_star_group_still_on_top_after_batch(self):
        root = self.make("根", None, "folder")
        plain = self.make("普通", root)
        star = self.make("星标", root)
        self.nodes.update_node(star, {"is_starred": True})

        self.batch.move_nodes([plain, star], root, 0)   # 插到最前也不许压过星标
        self.assertEqual(self.children_ids(root), [star, plain])

    def test_rejects_moving_into_own_descendant(self):
        root = self.make("根", None, "folder")
        child = self.make("子", root, "folder")
        grand = self.make("孙", child)
        with self.assertRaises(Exception):
            self.batch.move_nodes([root], grand)

    def test_rejects_target_equal_to_member(self):
        root = self.make("根", None, "folder")
        child = self.make("子", root, "folder")
        with self.assertRaises(Exception):
            self.batch.move_nodes([root], root)
        self.assertEqual(self.children_ids(root), [child])

    def test_parent_wins_over_selected_child(self):
        """父与子同时在名单里：子被剪掉，跟着父一起走，不做第二次移动。"""
        root = self.make("根", None, "folder")
        parent = self.make("父", root, "folder")
        child = self.make("子", parent)
        dst = self.make("目标", None, "folder")

        result = self.batch.move_nodes([parent, child], dst)
        self.assertEqual(result["moved"], [parent])
        self.assertEqual(self.children_ids(dst), [parent])
        self.assertEqual(self.node_repo.get(child).parent_id, parent)

    def test_one_persist_for_whole_batch(self):
        root = self.make("根", None, "folder")
        ids = [self.make(f"n{i}", root) for i in range(5)]
        dst = self.make("目标", None, "folder")

        hits = self.count_persist()
        self.batch.move_nodes(ids, dst)
        self.assertEqual(len(hits), 1, "五个节点必须只写一次盘")

    def test_missing_target_raises(self):
        a = self.make("A", None)
        with self.assertRaises(Exception):
            self.batch.move_nodes([a], 99999)


class TestDeleteMany(BatchCase):
    def test_one_snapshot_per_root_and_one_persist(self):
        root = self.make("根", None, "folder")
        parent = self.make("父", root, "folder")
        child = self.make("子", parent)
        other = self.make("另一个", root)
        self.nodes.save_content(child, "子笔记正文")

        hits = self.count_persist()
        result = self.batch.delete_nodes([parent, child, other])
        self.assertEqual(len(hits), 1, "两个根加一个后代必须只写一次盘")
        self.assertEqual(sorted(result["roots"]), sorted([parent, other]))

        trash = self.store.raw["trash"]
        self.assertEqual(len(trash), 2, "剪成反链后每个根一份快照，不含重复的父级")
        counts = sorted(item["count"] for item in trash)
        self.assertEqual(counts, [1, 2], "父的快照要带子节点，否则恢复出来是空壳")
        self.assertNotIn(child, [n.id for n in self.store.nodes])

    def test_contents_removed_with_nodes(self):
        root = self.make("根", None, "folder")
        a = self.make("A", root)
        self.nodes.save_content(a, "正文")
        self.batch.delete_nodes([root])
        self.assertEqual(self.content_repo.get(a), "", "正文读不到时统一是空串，不是 None")

    def test_empty_ids_raises(self):
        with self.assertRaises(Exception):
            self.batch.delete_nodes([])


class TestStarMany(BatchCase):
    def test_one_persist_and_idempotent(self):
        root = self.make("根", None, "folder")
        a = self.make("A", root)
        b = self.make("B", root)
        self.nodes.update_node(a, {"is_starred": True})

        hits = self.count_persist()
        result = self.batch.star_nodes([a, b, b], True)
        self.assertEqual(len(hits), 1)
        self.assertEqual(result["changed"], [b], "已经是星标的不算变化，也不重写 updated_at")
        self.assertTrue(all(self.node_repo.get(i).is_starred for i in (a, b)))

    def test_unstar_all(self):
        root = self.make("根", None, "folder")
        a = self.make("A", root)
        b = self.make("B", root)
        self.batch.star_nodes([a, b], True)
        self.batch.star_nodes([a, b], False)
        self.assertFalse(any(self.node_repo.get(i).is_starred for i in (a, b)))

    def test_keeps_parent_and_child_both_starred(self):
        """星标不剪父子：父子都加星是合法意图，剪掉就漏了一个。"""
        root = self.make("根", None, "folder")
        parent = self.make("父", root, "folder")
        child = self.make("子", parent)
        result = self.batch.star_nodes([parent, child], True)
        self.assertEqual(result["ids"], [parent, child])
        self.assertTrue(self.node_repo.get(child).is_starred)


if __name__ == "__main__":
    unittest.main()
