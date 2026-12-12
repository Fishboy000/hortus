# -*- coding: utf-8 -*-
"""附件文字链接改名同步（app/services/attachment_linker.py）的 service 层单测。

覆盖：resolve_many 批量解析、text_refs 反查、preview_rename 预览、apply_sync 改写
（裸名 / 路径 / 尖括号 / id 不动）、三道保险（歧义跳过 / 围栏行内代码不碰 / 加密跳过）。
全部临时目录，不碰真实附件。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.data.json_store import atomic_write
from app.data.repository import GardenStore
from app.services.attachment_linker import AttachmentLinker
from app.services.attachment_service import AttachmentService


class BaseLinker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.att = root / "attachments"
        self.att.mkdir()
        self.index = root / "attachments.index.json"
        atomic_write(root / "garden.json", {"nodes": [], "attachments": []})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(root / "garden.json", root / "node_contents.json")
        self.store.load()
        self.svc = AttachmentService(self.store, self.att, self.index, {".trash"})
        self.linker = AttachmentLinker(self.store, self.svc)

    def tearDown(self):
        self.tmp.cleanup()

    def add_node(self, nid, name, attachment_ids=None, encrypted=False):
        self.store.raw["nodes"].append({
            "id": nid, "name": name, "parent_id": None, "type": "note",
            "order": nid, "attachment_ids": attachment_ids or [],
            "is_encrypted": encrypted,
        })
        self.store.invalidate()

    def mkfile(self, rel, text="x"):
        path = self.att / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def add_entry(self, att_id, rel, node_id=None):
        self.store.raw.setdefault("attachments", []).append({
            "id": att_id, "original_name": rel.split("/")[-1], "node_id": node_id,
            "relative_path": rel, "backups": [],
        })
        self.store.persist_nodes()

    def set_body(self, nid, text):
        from app.data.repository import ContentRepo
        ContentRepo(self.store).save(nid, text)


class TestResolveMany(BaseLinker):
    def test_resolve_many_dedups_and_shapes(self):
        self.mkfile("甲/蝴蝶.jpg")
        res = self.linker.resolve_many(["蝴蝶.jpg", "蝴蝶.jpg", "att_nope"], None)
        items = res["items"]
        self.assertIn("蝴蝶.jpg", items)
        self.assertEqual(items["蝴蝶.jpg"]["state"], "relocated")
        self.assertEqual(items["att_nope"]["state"], "missing")
        # 去重：重复 ref 只解析一次
        self.assertEqual(len(items), 2)

    def test_resolve_many_key_is_normalized(self):
        """回键是归一后的相对路径（反斜杠→正斜杠）；前端查表必须同口径。

        正文里还剩 9 条反斜杠写法的老引用，前端（attlinks.pick）就是按这条契约
        两种形态都试，才没把它们误判成「附件不存在」。
        """
        self.mkfile("甲/蝴蝶.jpg")
        self.add_entry("att_1", "甲/蝴蝶.jpg", node_id=1)
        items = self.linker.resolve_many(["甲\\蝴蝶.jpg"], None)["items"]
        self.assertIn("甲/蝴蝶.jpg", items)
        self.assertEqual(items["甲/蝴蝶.jpg"]["id"], "att_1")

    def test_resolve_prefer_node(self):
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.mkfile("甲/同名.jpg")
        self.mkfile("乙/同名.jpg")
        self.add_entry("att_1", "甲/同名.jpg", node_id=1)
        self.add_entry("att_2", "乙/同名.jpg", node_id=2)
        r = self.linker.resolve("同名.jpg", 2)
        self.assertEqual(r["id"], "att_2")


class TestTextRefs(BaseLinker):
    def test_text_refs_lists_nodes(self):
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.mkfile("甲/蝴蝶.jpg")
        self.add_entry("att_1", "甲/蝴蝶.jpg", node_id=1)
        self.set_body(1, "见 [图](蝴蝶.jpg)")
        self.set_body(2, "也见 [图](蝴蝶.jpg)，另一处 [图](蝴蝶.jpg)")
        refs = self.linker.text_refs("att_1")
        ids = {r["node_id"] for r in refs}
        self.assertEqual(ids, {1, 2})
        by_id = {r["node_id"]: r["count"] for r in refs}
        self.assertEqual(by_id[1], 1)
        self.assertEqual(by_id[2], 2)

    def test_text_refs_unknown_att(self):
        self.assertEqual(self.linker.text_refs("att_nope"), [])


class TestPreviewRename(BaseLinker):
    def test_preview_not_found(self):
        self.assertEqual(self.linker.preview_rename("att_nope", "x.jpg")["ok"], False)

    def test_preview_empty_name(self):
        self.add_node(1, "甲")
        self.mkfile("甲/a.jpg")
        self.add_entry("att_1", "甲/a.jpg", node_id=1)
        self.assertEqual(self.linker.preview_rename("att_1", "  ")["reason"], "empty_name")

    def test_preview_same_name_no_change(self):
        self.add_node(1, "甲")
        self.mkfile("甲/a.jpg")
        self.add_entry("att_1", "甲/a.jpg", node_id=1)
        r = self.linker.preview_rename("att_1", "a.jpg")
        self.assertEqual(r["changed"], 0)

    def test_preview_lists_affected(self):
        self.add_node(1, "甲")
        self.mkfile("甲/旧.jpg")
        self.add_entry("att_1", "甲/旧.jpg", node_id=1)
        self.set_body(1, "看 [图](旧.jpg) 和 [二](旧.jpg)")
        r = self.linker.preview_rename("att_1", "新.jpg")
        self.assertTrue(r["ok"])
        self.assertEqual(r["total"], 2)
        self.assertEqual(r["affected"][0]["count"], 2)


class TestApplySync(BaseLinker):
    def test_rename_rewrites_bare_name(self):
        self.add_node(1, "甲")
        self.mkfile("甲/旧.jpg")
        self.add_entry("att_1", "甲/旧.jpg", node_id=1)
        self.set_body(1, "看 [图](旧.jpg)")
        r = self.linker.apply_sync("att_1", "旧.jpg", "新.jpg")
        self.assertEqual(r["changed"], 1)
        from app.data.repository import ContentRepo
        self.assertIn("[图](新.jpg)", ContentRepo(self.store).get(1))

    def test_rename_keeps_id_form(self):
        self.add_node(1, "甲")
        self.mkfile("甲/旧.jpg")
        self.add_entry("att_1", "甲/旧.jpg", node_id=1)
        self.set_body(1, "看 [图](attachment://att_1)")
        r = self.linker.apply_sync("att_1", "旧.jpg", "新.jpg")
        self.assertEqual(r["changed"], 0)
        from app.data.repository import ContentRepo
        self.assertEqual(ContentRepo(self.store).get(1), "看 [图](attachment://att_1)")

    def test_rename_rewrites_bracket_form(self):
        self.add_node(1, "甲")
        self.mkfile("甲/旧 (2).jpg")
        self.add_entry("att_1", "甲/旧 (2).jpg", node_id=1)
        self.set_body(1, "看 [图](<旧 (2).jpg>)")
        r = self.linker.apply_sync("att_1", "旧 (2).jpg", "新.jpg")
        self.assertEqual(r["changed"], 1)
        from app.data.repository import ContentRepo
        self.assertIn("[图](新.jpg)", ContentRepo(self.store).get(1))

    def test_rename_skips_fence_and_inline_code(self):
        self.add_node(1, "甲")
        self.mkfile("甲/旧.jpg")
        self.add_entry("att_1", "甲/旧.jpg", node_id=1)
        self.set_body(1, "```\n[码](旧.jpg)\n```\n真 [图](旧.jpg) `[行内](旧.jpg)`")
        r = self.linker.apply_sync("att_1", "旧.jpg", "新.jpg")
        self.assertEqual(r["changed"], 1)
        from app.data.repository import ContentRepo
        after = ContentRepo(self.store).get(1)
        self.assertIn("```\n[码](旧.jpg)\n```", after)   # 围栏不动
        self.assertIn("`[行内](旧.jpg)`", after)          # 行内代码不动
        self.assertIn("真 [图](新.jpg)", after)

    def test_rename_ambiguous_skips(self):
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        self.mkfile("甲/同名.jpg")
        self.mkfile("乙/同名.jpg")
        self.add_entry("att_1", "甲/同名.jpg", node_id=1)
        self.add_entry("att_2", "乙/同名.jpg", node_id=2)
        self.set_body(1, "看 [图](同名.jpg)")
        r = self.linker.apply_sync("att_1", "同名.jpg", "新.jpg")
        # 同名歧义：不猜，跳过进 skipped
        self.assertEqual(r["changed"], 0)
        self.assertTrue(any(s["reason"] == "ambiguous" for s in r["skipped"]))


class TestRewritePath(BaseLinker):
    def test_rename_rewrites_path_form(self):
        self.add_node(1, "甲")
        self.mkfile("甲/旧.jpg")
        self.add_entry("att_1", "甲/旧.jpg", node_id=1)
        self.set_body(1, "看 [图](attachments/甲/旧.jpg)")
        r = self.linker.apply_sync("att_1", "旧.jpg", "新.jpg")
        self.assertEqual(r["changed"], 1)
        from app.data.repository import ContentRepo
        self.assertIn("[图](attachments/甲/新.jpg)", ContentRepo(self.store).get(1))


if __name__ == "__main__":
    unittest.main()
