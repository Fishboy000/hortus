"""service / data 集成单测：用临时目录建库，不碰真实数据。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.data.json_store import atomic_write, load_json
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AppError
from app.services.graph_service import GraphService
from app.services.node_service import NodeService
from app.services.search_service import SearchService, make_snippet
from app.services.tag_service import TagService


class BaseCase(unittest.TestCase):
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
        self.search = SearchService(self.node_repo, self.content_repo)
        self.tags = TagService(self.node_repo, ["正面", "中性", "负面"])

    def tearDown(self):
        self.tmp.cleanup()

    def make_tree(self):
        folder = self.nodes.create_node("工作", None, "folder")
        note = self.nodes.create_node("周报", folder["id"], "note")
        return folder, note


class TestNodeCrud(BaseCase):
    def test_create_and_tree(self):
        folder, note = self.make_tree()
        tree = self.nodes.get_tree()
        self.assertEqual(len(tree), 1)
        self.assertEqual(tree[0]["children"][0]["name"], "周报")
        self.assertEqual(note["parent_id"], folder["id"])

    def test_empty_name_rejected(self):
        with self.assertRaises(AppError) as ctx:
            self.nodes.create_node("   ", None)
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_bad_type_rejected(self):
        with self.assertRaises(AppError):
            self.nodes.create_node("x", None, "unknown")

    def test_detail_has_path_and_content(self):
        folder, note = self.make_tree()
        self.nodes.save_content(note["id"], "# 标题\n正文")
        detail = self.nodes.get_detail(note["id"])
        self.assertEqual([c["name"] for c in detail["path"]], ["工作", "周报"])
        self.assertIn("正文", detail["content"])

    def test_rename(self):
        _, note = self.make_tree()
        self.nodes.update_node(note["id"], {"name": "周报v2"})
        self.assertEqual(self.node_repo.get(note["id"]).name, "周报v2")

    def test_move_cycle_rejected(self):
        folder, _ = self.make_tree()
        sub = self.nodes.create_node("子", folder["id"], "folder")
        with self.assertRaises(AppError) as ctx:
            self.nodes.move_node(folder["id"], sub["id"])
        self.assertEqual(ctx.exception.code, "CYCLE_DETECTED")

    def test_delete_soft_keeps_snapshot(self):
        """删除文件夹时必须连同子笔记正文一起进回收站，否则等于丢数据。"""
        folder, note = self.make_tree()
        self.nodes.save_content(note["id"], "要保留的内容")
        res = self.nodes.delete_node(folder["id"])
        self.assertEqual(len(res["removed"]), 2)
        self.assertEqual(self.node_repo.all(), [])

        raw = load_json(self.garden)
        self.assertEqual(len(raw["trash"]), 1)
        snap = raw["trash"][0]
        self.assertEqual(snap["count"], 2)
        contents = [item["content"] for item in snap["items"]]
        self.assertIn("要保留的内容", contents)
        names = [item["node"]["name"] for item in snap["items"]]
        self.assertIn("周报", names)

    def test_persist_survives_reload(self):
        _, note = self.make_tree()
        self.nodes.save_content(note["id"], "落盘测试")
        fresh = GardenStore(self.garden, self.contents)
        fresh.load()
        names = [n.name for n in fresh.nodes]
        self.assertIn("周报", names)
        self.assertEqual(ContentRepo(fresh).get(note["id"]), "落盘测试")


class TestSearch(BaseCase):
    def test_find_by_name_and_content(self):
        _, note = self.make_tree()
        self.nodes.save_content(note["id"], "本周完成了重构，风险已收敛。")
        by_name = self.search.query("周报")
        by_body = self.search.query("重构")
        self.assertEqual(by_name[0]["id"], note["id"])
        self.assertEqual(by_body[0]["matched_in"], "content")
        self.assertTrue(by_body[0]["snippet"])

    def test_empty_keyword(self):
        self.assertEqual(self.search.query("  "), [])

    def test_snippet_marks_edges(self):
        text = "开头" * 30 + "关键词" + "结尾" * 30
        snip = make_snippet(text, "关键词", 20)
        self.assertIn("关键词", snip)
        self.assertTrue(snip.startswith("…"))
        self.assertTrue(snip.endswith("…"))


class TestTags(BaseCase):
    def test_tree_counts(self):
        folder, _ = self.make_tree()
        self.nodes.update_node(folder["id"], {"tags": ["情绪/正面/愉悦"]})
        tree = self.tags.tree()
        self.assertEqual(tree[0]["name"], "情绪")
        self.assertEqual(tree[0]["count"], 1)

    def test_filter_is_and(self):
        a, _ = self.make_tree()
        b = self.nodes.create_node("另一个", None, "note")
        self.nodes.update_node(a["id"], {"tags": ["情绪/正面", "观鸟"]})
        self.nodes.update_node(b["id"], {"tags": ["观鸟"]})
        self.assertEqual(self.tags.filter_ids(["观鸟"]), [a["id"], b["id"]])
        self.assertEqual(self.tags.filter_ids(["观鸟", "情绪"]), [a["id"]])
        self.assertEqual(self.tags.filter_ids([]), [])

    def test_filter_by_parent_prefix(self):
        folder, _ = self.make_tree()
        self.nodes.update_node(folder["id"], {"tags": ["情绪/负面/紧张"]})
        self.assertEqual(self.tags.filter_ids(["情绪"]), [folder["id"]])


class TestTagManage(BaseCase):
    def test_rename_moves_descendants(self):
        folder, _ = self.make_tree()
        self.nodes.update_node(folder["id"], {"tags": ["情绪/正面/愉悦"]})
        res = self.tags.rename("情绪", "心情")
        self.assertEqual(res, {"tags": 1, "nodes": 1, "merged": False})
        self.assertEqual(self.tags.all_tags(), ["心情/正面/愉悦"])
        raw = load_json(self.garden)
        tags = [n["tags"] for n in raw["nodes"] if n["id"] == folder["id"]][0]
        self.assertEqual(tags, ["心情/正面/愉悦"])

    def test_rename_collision_requires_merge(self):
        a, _ = self.make_tree()
        b = self.nodes.create_node("另一个", None, "note")
        self.nodes.update_node(a["id"], {"tags": ["情绪/正面", "心情/正面"]})
        self.nodes.update_node(b["id"], {"tags": ["心情/正面"]})
        with self.assertRaises(AppError) as ctx:
            self.tags.rename("情绪", "心情")
        self.assertEqual(ctx.exception.code, "TAG_EXISTS")

        res = self.tags.rename("情绪", "心情", merge=True)
        self.assertTrue(res["merged"])
        self.assertEqual(self.tags.all_tags(), ["心情/正面"])
        # 同一节点上的源/目标重复标签要自动去重
        self.assertEqual(self.node_repo.get(a["id"]).tags, ["心情/正面"])
        self.assertEqual(self.node_repo.get(b["id"]).tags, ["心情/正面"])

    def test_rename_rejects_moving_into_child(self):
        folder, _ = self.make_tree()
        self.nodes.update_node(folder["id"], {"tags": ["情绪"]})
        with self.assertRaises(AppError) as ctx:
            self.tags.rename("情绪", "情绪/正面")
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_rename_missing_source(self):
        with self.assertRaises(AppError) as ctx:
            self.tags.rename("不存在", "新")
        self.assertEqual(ctx.exception.code, "NOT_FOUND")

    def test_rename_normalizes_path(self):
        folder, _ = self.make_tree()
        self.nodes.update_node(folder["id"], {"tags": ["工作"]})
        res = self.tags.rename(" 工作/ ", " 生活//日常 ")
        self.assertEqual(res["nodes"], 1)
        self.assertEqual(self.tags.all_tags(), ["生活/日常"])

    def test_delete_subtree(self):
        a, _ = self.make_tree()
        b = self.nodes.create_node("另一个", a["id"], "note")
        self.nodes.update_node(a["id"], {"tags": ["情绪/正面/愉悦", "观鸟"]})
        self.nodes.update_node(b["id"], {"tags": ["情绪/负面", "情绪/正面"]})
        res = self.tags.delete("情绪")
        self.assertEqual(res, {"tags": 3, "nodes": 2})
        self.assertEqual(self.node_repo.get(a["id"]).tags, ["观鸟"])
        self.assertEqual(self.node_repo.get(b["id"]).tags, [])
        self.assertEqual(self.tags.all_tags(), ["观鸟"])

    def test_delete_missing(self):
        with self.assertRaises(AppError) as ctx:
            self.tags.delete("不存在")
        self.assertEqual(ctx.exception.code, "NOT_FOUND")

    def test_dirty_tags_operable_by_display_path(self):
        """旧数据 `a//b`、`情绪/ 正面` 在树里显示成清洗后的路径，按它必须能删/改。"""
        a, _ = self.make_tree()
        self.nodes.update_node(a["id"], {"tags": ["情绪/ 正面", "a//b"]})
        res = self.tags.rename("情绪/正面", "情绪/负向")
        self.assertEqual(res["nodes"], 1)
        self.assertEqual(self.tags.delete("a/b"), {"tags": 1, "nodes": 1})
        self.assertEqual(self.node_repo.get(a["id"]).tags, ["情绪/负向"])

    def test_rename_same_path_is_noop(self):
        folder, _ = self.make_tree()
        self.nodes.update_node(folder["id"], {"tags": ["工作/日常"]})
        before = self.garden.read_bytes()
        res = self.tags.rename(" 工作//日常/ ", "工作/日常")
        self.assertEqual(res, {"tags": 0, "nodes": 0, "merged": False})
        self.assertEqual(self.garden.read_bytes(), before)

    def test_counts_use_canonical_paths(self):
        folder, _ = self.make_tree()
        self.nodes.update_node(folder["id"], {"tags": ["a//b", "a/b/c"]})
        self.assertEqual(self.tags.counts(), {"a": 1, "a/b": 1, "a/b/c": 1})

    def test_delete_many_prunes_nested(self):
        a, _ = self.make_tree()
        b = self.nodes.create_node("另一个", None, "note")
        self.nodes.update_node(a["id"], {"tags": ["a", "a/b", "x/y"]})
        self.nodes.update_node(b["id"], {"tags": ["x/y", "keep"]})
        res = self.tags.delete_many(["a/b", "x", "a"])
        self.assertEqual(res, {"tags": 3, "nodes": 2, "paths": ["a", "x"]})
        self.assertEqual(self.node_repo.get(a["id"]).tags, [])
        self.assertEqual(self.node_repo.get(b["id"]).tags, ["keep"])

    def test_delete_many_missing_rejects_whole(self):
        folder, _ = self.make_tree()
        self.nodes.update_node(folder["id"], {"tags": ["保留/子"]})
        before = self.garden.read_bytes()
        with self.assertRaises(AppError) as ctx:
            self.tags.delete_many(["保留", "不存在"])
        self.assertEqual(ctx.exception.code, "NOT_FOUND")
        self.assertEqual(self.garden.read_bytes(), before)
        self.assertEqual(self.tags.all_tags(), ["保留/子"])

    def test_delete_many_argument_checks(self):
        folder, _ = self.make_tree()
        self.nodes.update_node(folder["id"], {"tags": ["a"]})
        for paths in ([], [""], ["a", "  "]):
            with self.assertRaises(AppError) as ctx:
                self.tags.delete_many(paths)
            self.assertEqual(ctx.exception.code, "INVALID_ARG")
        self.assertEqual(self.tags.all_tags(), ["a"])

    def test_delete_many_writes_once_and_fixes_dirty(self):
        folder, _ = self.make_tree()
        self.nodes.update_node(folder["id"], {"tags": ["a//b", "c"]})
        calls = {"n": 0}
        origin = self.store.persist_nodes

        def counting():
            calls["n"] += 1
            return origin()

        self.store.persist_nodes = counting
        res = self.tags.delete_many(["a/b", "c"])
        self.store.persist_nodes = origin
        self.assertEqual(res["tags"], 2)
        self.assertEqual(calls["n"], 1)
        self.assertEqual(self.tags.all_tags(), [])


class TestGraphPayload(BaseCase):
    """图谱只读装配：分层用的 kids / has_content 必须和库一致，且不能带正文。"""

    def test_layering_fields(self):
        folder, note = self.make_tree()
        empty = self.nodes.create_node("空壳", folder["id"], "folder")
        self.nodes.save_content(note["id"], "正文")
        data = GraphService(self.node_repo, self.content_repo).build()
        by_id = {n["id"]: n for n in data["nodes"]}
        self.assertEqual(by_id[folder["id"]]["kids"], 2)
        self.assertFalse(by_id[folder["id"]]["has_content"])
        self.assertEqual(by_id[empty["id"]]["kids"], 0)
        self.assertFalse(by_id[empty["id"]]["has_content"])
        self.assertTrue(by_id[note["id"]]["has_content"])
        self.assertNotIn("content", by_id[note["id"]])


if __name__ == "__main__":
    unittest.main()
