"""回收站单测：两种数据结构的兼容、恢复、落根、id 冲突、彻底删、清空。

全部用临时目录建库，不碰真实数据。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AppError
from app.services.node_service import NodeService
from app.services.trash_service import TrashService


class BaseTrash(unittest.TestCase):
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
        self.trash = TrashService(self.node_repo, self.content_repo)

    def tearDown(self):
        self.tmp.cleanup()

    def make_nested(self):
        """建 文件夹/笔记 并删掉，产生一条 v2 嵌套结构的回收站条目。"""
        folder = self.nodes.create_node("工作", None, "folder")
        note = self.nodes.create_node("周报", folder["id"], "note")
        self.nodes.save_content(note["id"], "本周做了三件事")
        self.nodes.delete_node(folder["id"])
        return folder, note


class TestListEntries(BaseTrash):
    def test_nested_entry_count_and_where(self):
        folder, _ = self.make_nested()
        data = self.trash.list_entries()
        self.assertEqual(data["total"], 1)
        item = data["items"][0]
        self.assertEqual(item["name"], "工作")
        self.assertEqual(item["count"], 2)
        self.assertEqual(item["where"], "根目录")
        self.assertEqual(item["index"], 0)

    def test_where_shows_parent_chain(self):
        keep = self.nodes.create_node("保留", None, "folder")
        gone = self.nodes.create_node("要删的", keep["id"], "folder")
        self.nodes.delete_node(gone["id"])
        data = self.trash.list_entries()
        self.assertEqual(data["items"][0]["where"], "保留")

    def test_flat_entries_listed_even_with_duplicate_ids(self):
        """旧数据里 510 出现两次，按 id 找必错——所以列表必须靠下标区分。"""
        self.store.raw["trash"] = [
            {"id": 510, "name": "1111", "deleted_at": "t1", "child_ids": [511]},
            {"id": 510, "name": "123", "deleted_at": "t2", "child_ids": []},
        ]
        data = self.trash.list_entries()
        self.assertEqual(data["total"], 2)
        self.assertEqual([i["name"] for i in data["items"]], ["1111", "123"])
        self.assertEqual([i["count"] for i in data["items"]], [2, 1])

    def test_junk_entries_do_not_crash_listing(self):
        self.store.raw["trash"] = ["不是字典", {"no_id": True}, None]
        data = self.trash.list_entries()
        self.assertEqual(data["total"], 3)

    def test_allowed_filters_by_root_or_parent_keeps_index(self):
        """外部 agent 只看得到根或原父节点在范围里的条目；下标必须还是界面里的下标。"""
        folder, note = self.make_nested()
        self.store.raw["trash"].append(
            {"id": 900, "name": "范围外", "deleted_at": "t", "child_ids": []})
        by_folder = self.trash.list_entries(allowed={folder["id"]})
        self.assertEqual([i["name"] for i in by_folder["items"]], ["工作"])
        self.assertEqual(by_folder["items"][0]["index"], 0)    # 保留原下标
        self.assertEqual(self.trash.list_entries(allowed={note["id"]})["total"], 0)
        self.assertEqual(self.trash.list_entries(allowed={999})["total"], 0)

    def test_descendant_scope_does_not_leak_outside_ancestor(self):
        """范围根被范围外的父目录连带删除时，不能把父目录整条放给外部。"""
        outside = self.nodes.create_node("范围外父目录", None, "folder")
        inside = self.nodes.create_node("范围根", outside["id"], "folder")
        self.nodes.delete_node(outside["id"])
        data = self.trash.list_entries(allowed={inside["id"]})
        self.assertEqual(data["total"], 0)

    def test_allowed_uses_original_parent_for_deleted_subtree(self):
        """删除后子树已不在 live 树里，只能靠条目的原父节点判断是否在范围内。"""
        keep = self.nodes.create_node("保留", None, "folder")
        gone = self.nodes.create_node("删掉的", keep["id"], "folder")
        self.nodes.delete_node(gone["id"])
        data = self.trash.list_entries(allowed={keep["id"]})
        self.assertEqual([i["name"] for i in data["items"]], ["删掉的"])


class TestRestore(BaseTrash):
    def test_restore_nested_subtree_keeps_content(self):
        folder, note = self.make_nested()
        result = self.trash.restore(0)

        self.assertEqual(sorted(result["restored"]), sorted([folder["id"], note["id"]]))
        detail = self.nodes.get_detail(note["id"])
        self.assertEqual(detail["content"], "本周做了三件事")
        self.assertEqual(detail["node"]["parent_id"], folder["id"])
        self.assertEqual(self.store.raw["trash"], [])

    def test_restore_falls_back_to_root_when_parent_gone(self):
        top = self.nodes.create_node("A", None, "folder")
        mid = self.nodes.create_node("B", top["id"], "folder")
        self.nodes.create_node("笔记", mid["id"], "note")
        self.nodes.delete_node(mid["id"])          # trash[0]：B 子树，原父 A
        self.nodes.delete_node(top["id"])          # trash[1]：A

        self.trash.restore(0)                      # A 已不在，B 只能落根
        self.assertIsNone(self.nodes.get_detail(mid["id"])["node"]["parent_id"])

    def test_restore_remaps_ids_on_conflict(self):
        folder = self.nodes.create_node("老文件夹", None, "folder")
        self.nodes.create_node("老笔记", folder["id"], "note")
        self.nodes.delete_node(folder["id"])       # nodes 空了
        fresh = self.nodes.create_node("新建", None, "note")   # 拿回了 id=1

        result = self.trash.restore(0)
        self.assertEqual(self.node_repo.get(fresh["id"]).name, "新建")   # 没被覆盖
        restored = result["restored"]
        self.assertNotIn(fresh["id"], restored)
        by_name = {self.node_repo.get(i).name: i for i in restored}
        self.assertEqual(set(by_name), {"老文件夹", "老笔记"})
        self.assertEqual(self.node_repo.get(by_name["老笔记"]).parent_id,
                         by_name["老文件夹"])

    def test_restore_flat_entry_with_inline_content(self):
        self.store.raw["trash"] = [{
            "id": 900, "name": "旧笔记", "parent_id": None, "type": "note",
            "content": "旧正文", "tags": ["情绪/正面"], "is_starred": True,
            "deleted_at": "2026-05-03 12:00:00", "original_parent_id": None,
            "child_ids": [],
        }]
        self.trash.restore(0)

        node = self.node_repo.get(900)
        self.assertEqual(node.name, "旧笔记")
        self.assertEqual(self.content_repo.get(900), "旧正文")
        self.assertTrue(node.is_starred)
        self.assertEqual(node.tags, ["情绪/正面"])
        self.assertEqual(self.store.raw["trash"], [])

    def test_restore_flat_keeps_parent_when_alive(self):
        parent = self.nodes.create_node("父", None, "folder")
        self.store.raw["trash"] = [{
            "id": 901, "name": "子", "type": "note", "content": "",
            "deleted_at": "t", "original_parent_id": parent["id"], "child_ids": [],
        }]
        self.trash.restore(0)
        self.assertEqual(self.node_repo.get(901).parent_id, parent["id"])


class TestPurgeAndEmpty(BaseTrash):
    def test_purge_removes_only_that_entry(self):
        self.make_nested()
        other = self.nodes.create_node("另一条", None, "note")
        self.nodes.delete_node(other["id"])
        self.assertEqual(self.trash.list_entries()["total"], 2)

        self.trash.purge(0)
        data = self.trash.list_entries()
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["items"][0]["name"], "另一条")

    def test_empty_clears_all(self):
        self.make_nested()
        result = self.trash.empty()
        self.assertEqual(result["count"], 1)
        self.assertEqual(self.trash.list_entries()["total"], 0)

    def test_bad_index_rejected(self):
        self.make_nested()
        for bad in (5, -1):
            with self.assertRaises(AppError) as ctx:
                self.trash.restore(bad)
            self.assertEqual(ctx.exception.code, "INVALID_ARG")


class TestDeleteWritesTrashWithNode(BaseTrash):
    """删除节点与回收站快照必须落在同一次 persist_nodes 里（2026-11-18 审查 P1）。

    旧顺序是「remove → drop_from_disk → 再 append(snapshot) → 再写一次盘」：
    两次落盘之间节点已从 garden.json 消失、trash 里还没有它，中途崩溃 / 进程被杀
    就是不可恢复窗口（只剩 .bak 滚动快照能救，而它只留 10 份）。
    """

    def test_没有只删不记的中间落盘(self):
        note = self.nodes.create_node("要删的", None, "note")
        self.nodes.save_content(note["id"], "正文")
        gaps: list[int] = []
        real = self.store.persist_nodes

        def spy():                       # 落盘后再看：这份 raw 就是刚写出去的内容
            real()
            ids = {raw["id"] for raw in self.store.raw.get("nodes") or []}
            if note["id"] not in ids:
                gaps.append(len(self.store.raw.get("trash") or []))

        self.store.persist_nodes = spy
        try:
            self.nodes.delete_node(note["id"])
        finally:
            self.store.persist_nodes = real

        self.assertTrue(gaps, "删除过程中至少要落一次盘")
        self.assertTrue(all(count > 0 for count in gaps),
                        f"有落盘时节点已删、回收站却还是空的：{gaps}")
        self.assertEqual(self.trash.list_entries()["total"], 1)


class TestTrashApiSplit(BaseTrash):
    """首屏只取节点、附件随后补：回收站打开慢的直接原因就是附件扫描挡在前面。"""

    class _Attachments:
        def __init__(self):
            self.calls = 0

        def list_entries(self):
            self.calls += 1
            return {"total": 0, "items": [], "supported": True}

    def test_nodes_only_does_not_scan_attachments(self):
        from app.api.handlers.trash import TrashApi
        att = self._Attachments()
        api = TrashApi(self.trash, att)
        res = api.list({"nodes": True, "attachments": False})
        self.assertTrue(res["ok"])
        self.assertEqual(res["data"]["total"], 0)
        self.assertIsNone(res["data"]["attachments"])
        self.assertEqual(att.calls, 0)

    def test_attachments_only_skips_node_list(self):
        from app.api.handlers.trash import TrashApi
        att = self._Attachments()
        api = TrashApi(self.trash, att)
        res = api.list({"nodes": False, "attachments": True})
        self.assertTrue(res["ok"])
        self.assertEqual(res["data"]["items"], [])
        self.assertTrue(res["data"]["attachments"]["supported"])
        self.assertEqual(att.calls, 1)


if __name__ == "__main__":
    unittest.main()
