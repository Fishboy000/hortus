"""外部 agent 写入 / 删除用例（IngestService）。

守四件事：写进来的节点与界面新建同一条路（同父同名同类型仍判重）、
`reuse` 只在显式要求时才改写、文件夹也能带正文（文件夹笔记）、写正文失败要回滚不留空壳。
附件那条单独验「归属节点 + 名字缺省用原文件名」。
删除验两件：节点软删进回收站（子树一起走、dry_run 不碰库）、附件删除先认身份。
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AppError
from app.events import subscribe, unsubscribe
from app.services.ingest_service import IngestService, NoteSpec
from app.services.node_service import NodeService


class _Attachments:
    def index_by_id(self) -> dict:
        return {}

    def entries(self) -> list:
        return []


class _Ops:
    """假附件写侧：记下 import_file / delete 的入参。"""

    def __init__(self):
        self.calls = []
        self.deleted = []

    def import_file(self, node_id, source, name=""):
        self.calls.append((node_id, source, name))
        return {"id": "att_test", "name": name or Path(source).name,
                "rel": f"草稿箱/{Path(source).name}"}

    def delete(self, att_id):
        self.deleted.append(att_id)
        return {"removed": [att_id], "recycled": True, "refs": []}


class _View:
    """假附件读侧：只提供 entries()（删除前认名字用）。"""

    def __init__(self, entries=None):
        self._entries = entries or []

    def entries(self) -> list:
        return self._entries

    def total(self) -> int:
        return len(self._entries)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        garden = root / "garden.json"
        contents = root / "node_contents.json"
        atomic_write(garden, {"nodes": [], "trash": []})
        atomic_write(contents, {})
        self.store = GardenStore(garden, contents)
        self.store.load()
        self.node_service = NodeService(NodeRepo(self.store), ContentRepo(self.store),
                                        _Attachments())
        self.ops = _Ops()
        self.svc = IngestService(self.node_service, self.ops)
        self.root = self.node_service.create_node(name="草稿箱", parent_id=None,
                                                 node_type="folder")["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def _spec(self, **kw) -> NoteSpec:
        kw.setdefault("name", "测试篇")
        kw.setdefault("parent_id", self.root)
        return NoteSpec(**kw)

    def _titles(self) -> list[str]:
        return [n.name for n in self.node_service.nodes.all()]


class TestUpsert(Base):
    def test_create_with_content(self):
        out = self.svc.upsert(self._spec(content="第一行\n第二行", tags=["测试"]))
        self.assertFalse(out["reused"])
        self.assertEqual(out["name"], "测试篇")
        self.assertEqual(out["content_len"], 7)
        self.assertIn("草稿箱", out["path"])
        detail = self.node_service.get_detail(out["id"])
        self.assertEqual(detail["content"], "第一行\n第二行")
        self.assertEqual(detail["node"]["tags"], ["测试"])

    def test_duplicate_reports_conflict(self):
        self.svc.upsert(self._spec())
        with self.assertRaises(AppError) as ctx:
            self.svc.upsert(self._spec(content="不该建第二篇"))
        self.assertEqual(ctx.exception.code, "NODE_NAME_EXISTS")
        self.assertEqual(self._titles().count("测试篇"), 1)

    def test_reuse_rewrites_body(self):
        first = self.svc.upsert(self._spec(content="旧正文"))
        again = self.svc.upsert(self._spec(content="新正文", reuse=True))
        self.assertTrue(again["reused"])
        self.assertEqual(again["id"], first["id"])
        self.assertEqual(self.node_service.get_detail(first["id"])["content"], "新正文")
        self.assertEqual(self._titles().count("测试篇"), 1)

    def test_reuse_only_same_kind(self):
        """同名文件夹在，笔记仍应另建 —— 判重按「父 + 名 + 类型」。"""
        self.svc.upsert(self._spec(name="同名", node_type="folder"))
        note = self.svc.upsert(self._spec(name="同名", reuse=True))
        self.assertFalse(note["reused"])
        self.assertEqual(note["type"], "note")

    def test_folder_can_hold_body(self):
        """文件夹也能带正文（界面里就是「文件夹笔记」；docview 正文优先于子项概览）。"""
        out = self.svc.upsert(self._spec(name="文件夹笔记", node_type="folder",
                                         content="目录页正文"))
        detail = self.node_service.get_detail(out["id"])
        self.assertEqual(detail["node"]["type"], "folder")
        self.assertEqual(detail["content"], "目录页正文")

    def test_unknown_type_rejected(self):
        with self.assertRaises(AppError) as ctx:
            self.svc.upsert(self._spec(node_type="canvas"))
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_blank_title_rejected(self):
        with self.assertRaises(AppError) as ctx:
            self.svc.upsert(self._spec(name="   "))
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_body_limit(self):
        with self.assertRaises(AppError) as ctx:
            self.svc.upsert(self._spec(content="x" * 200_001))
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_tags_dedup_and_cap(self):
        out = self.svc.upsert(self._spec(tags=["甲", "甲", " 乙 ", "", "丙"]))
        tags = self.node_service.get_detail(out["id"])["node"]["tags"]
        self.assertEqual(tags, ["甲", "乙", "丙"])

    def test_crlf_normalized(self):
        out = self.svc.upsert(self._spec(content="a\r\nb"))
        self.assertEqual(self.node_service.get_detail(out["id"])["content"], "a\nb")


class TestEvents(Base):
    """外部入口改完要广播 `agent:changed`：前端只认这一条做「清缓存 + 重载当前正文」。"""

    def test_upsert_broadcasts_changed(self):
        got = []
        handler = got.append
        subscribe("agent:changed", handler)
        try:
            out = self.svc.upsert(NoteSpec(name="事件篇", content="正文", parent_id=self.root))
        finally:
            unsubscribe("agent:changed", handler)
        last = got[-1]
        self.assertEqual(last["ids"], [out["id"]])
        self.assertEqual(last["parent_id"], self.root)
        self.assertFalse(last["deleted"])

    def test_delete_broadcasts_subtree_ids(self):
        parent = self.svc.upsert(NoteSpec(name="事件目录", parent_id=self.root,
                                         node_type="folder"))
        child = self.svc.upsert(NoteSpec(name="事件子篇", parent_id=parent["id"]))
        got = []
        handler = got.append
        subscribe("agent:changed", handler)
        try:
            self.svc.delete_node(parent["id"])
        finally:
            unsubscribe("agent:changed", handler)
        last = got[-1]
        self.assertEqual(sorted(last["ids"]), sorted([parent["id"], child["id"]]))
        self.assertEqual(last["parent_id"], self.root)
        self.assertTrue(last["deleted"])


class TestRollback(Base):
    def test_write_failure_leaves_no_shell(self):
        original = self.node_service.save_content

        def boom(node_id, text):
            raise RuntimeError("磁盘满了")
        self.node_service.save_content = boom
        try:
            with self.assertRaises(RuntimeError):
                self.svc.upsert(self._spec(content="写不进去"))
        finally:
            self.node_service.save_content = original
        self.assertNotIn("测试篇", self._titles())
        trash = json.dumps(self.store.raw.get("trash") or [], ensure_ascii=False)
        self.assertIn("测试篇", trash)      # 软删进回收站，用户仍能还原


class TestAttach(Base):
    def test_import_keeps_name(self):
        src = str(Path(self.tmp.name) / "原图.jpg")
        out = self.svc.import_attachment(self.root, src, "落地名.jpg")
        self.assertEqual(self.ops.calls[-1], (self.root, src, "落地名.jpg"))
        self.assertEqual(out["node_id"], self.root)
        self.assertEqual(out["name"], "落地名.jpg")

    def test_import_without_service(self):
        svc = IngestService(self.node_service, None)
        with self.assertRaises(AppError) as ctx:
            svc.import_attachment(self.root, str(Path(self.tmp.name) / "a.md"))
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_ping_counts(self):
        out = self.svc.ping()
        self.assertTrue(out["agent"])
        self.assertEqual(out["nodes"], 1)
        self.assertEqual(out["attachments"], 0)


class TestDelete(Base):
    def test_delete_node_soft(self):
        note = self.svc.upsert(self._spec(content="待删"))
        out = self.svc.delete_node(note["id"])
        self.assertFalse(out["dry_run"])
        self.assertTrue(out["trash"])
        self.assertEqual(out["removed_count"], 1)
        self.assertNotIn(note["id"], [n.id for n in self.node_service.nodes.all()])
        trash = json.dumps(self.store.raw.get("trash") or [], ensure_ascii=False)
        self.assertIn("测试篇", trash)          # 进回收站，用户仍能还原

    def test_delete_folder_takes_subtree(self):
        folder = self.svc.upsert(self._spec(name="目录", node_type="folder"))["id"]
        self.svc.upsert(NoteSpec(name="子篇", parent_id=folder, content="子"))
        out = self.svc.delete_node(folder)
        self.assertEqual(out["removed_count"], 2)
        self.assertNotIn("目录", self._titles())
        self.assertNotIn("子篇", self._titles())

    def test_dry_run_keeps_everything(self):
        folder = self.svc.upsert(self._spec(name="目录", node_type="folder"))["id"]
        self.svc.upsert(NoteSpec(name="子篇", parent_id=folder))
        out = self.svc.delete_node(folder, dry_run=True)
        self.assertTrue(out["dry_run"])
        self.assertEqual(out["removed_count"], 2)
        self.assertIn("目录", self._titles())
        self.assertIn("子篇", self._titles())
        self.assertFalse(self.store.raw.get("trash"))

    def test_unknown_node(self):
        with self.assertRaises(AppError) as ctx:
            self.svc.delete_node(999999)
        self.assertEqual(ctx.exception.code, "NODE_NOT_FOUND")


class TestDetach(Base):
    def _svc(self, entries):
        return IngestService(self.node_service, self.ops, _View(entries))

    def test_dry_run_reports_name(self):
        svc = self._svc([{"id": "att_x", "original_name": "图.png",
                          "relative_path": "草稿箱/图.png", "node_id": self.root}])
        out = svc.delete_attachment("att_x", dry_run=True)
        self.assertEqual(out["name"], "图.png")
        self.assertTrue(out["dry_run"])
        self.assertEqual(self.ops.deleted, [])

    def test_delete_calls_ops(self):
        svc = self._svc([{"id": "att_x", "relative_path": "草稿箱/图.png",
                          "node_id": self.root}])
        out = svc.delete_attachment("att_x")
        self.assertEqual(self.ops.deleted, ["att_x"])
        self.assertTrue(out["recycled"])
        self.assertFalse(out["dry_run"])

    def test_unknown_attachment(self):
        svc = self._svc([])
        with self.assertRaises(AppError) as ctx:
            svc.delete_attachment("att_missing")
        self.assertEqual(ctx.exception.code, "ATTACHMENT_NOT_FOUND")


if __name__ == "__main__":
    unittest.main()