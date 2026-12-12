# -*- coding: utf-8 -*-
"""附件文字链接 / 插入附件的边界单测（只新增，不动已有用例）。

覆盖两类边界，断言值均为实测口径：
A. 扫描器（attachment_lookup.scan_text_refs）纯函数边界：
   图片/链接带空格文件名、混合保序、空 dest、图片 alt 特殊字符、尖括号+空格、
   裸 ) 截断、未闭合围栏、反斜杠归一。
B. 改名同步（attachment_linker）service 边界：
   图片带空格改名改写、链接带空格改名、新名含 ) 生成尖括号、子串不误改、幂等、
   图片+链接混合改写。

不碰真实附件，纯函数 / 临时目录。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.core.attachment_lookup import (
    ref_form,
    scan_text_refs,
    scan_texts_refs,
)
from app.data.json_store import atomic_write
from app.data.repository import ContentRepo, GardenStore
from app.services.attachment_linker import AttachmentLinker
from app.services.attachment_service import AttachmentService


class TestScanBoundary(unittest.TestCase):
    """扫描器纯函数边界：图片/链接口径与前端 markdown.js 对齐。"""

    def test_image_with_space_filename(self):
        # 前端图片正则 [^)\s][^)]* 支持带空格文件名，后端必须一致扫到
        self.assertEqual(scan_text_refs("![](带 空格.jpg)"), [("带 空格.jpg", "name")])

    def test_link_with_space_filename(self):
        self.assertEqual(scan_text_refs("[描述](带 空格.jpg)"), [("带 空格.jpg", "name")])

    def test_mixed_preserves_document_order(self):
        # 图片与链接交错出现时，按正文顺序返回，不是「图片全在前」
        text = "先 [A](b.jpg) 再 ![C](d.jpg) 后 [E](f.jpg)"
        self.assertEqual(scan_text_refs(text),
                         [("b.jpg", "name"), ("d.jpg", "name"), ("f.jpg", "name")])

    def test_image_alt_with_space_and_special(self):
        self.assertEqual(scan_text_refs("![我的 截图](a.jpg)"), [("a.jpg", "name")])
        self.assertEqual(scan_text_refs("![截图(2)](a.jpg)"), [("a.jpg", "name")])

    def test_empty_dest_ignored(self):
        self.assertEqual(scan_text_refs("![]()"), [])
        self.assertEqual(scan_text_refs("[]()"), [])
        self.assertEqual(scan_text_refs("[x]()"), [])

    def test_dest_leading_space_ignored(self):
        # 与前端一致：dest 首字符是空格时不认作引用
        self.assertEqual(scan_text_refs("![]( x.jpg)"), [])

    def test_bracket_dest_with_space(self):
        self.assertEqual(scan_text_refs("[x](<带 空格.jpg>)"), [("带 空格.jpg", "name")])

    def test_name_with_open_paren(self):
        # 名字含 ( 在 label 与 dest 里都合法
        self.assertEqual(scan_text_refs("[a(b.jpg](a(b.jpg)"), [("a(b.jpg", "name")])

    def test_bare_close_paren_truncates(self):
        # 裸 ) 名字会提前闭合 dest，扫到的是截断串（bracket / id 形式的存在理由）
        self.assertEqual(scan_text_refs("[x](带).jpg)"), [("带", "name")])

    def test_unclosed_fence_not_protected(self):
        # 只有一个 ``` 时 FENCE_RE 匹配不上，里面照扫（与 linktext 同口径）
        refs = scan_text_refs("```\n[x](y.jpg)\n[z](w.jpg)")
        self.assertEqual(refs, [("y.jpg", "name"), ("w.jpg", "name")])

    def test_backslash_normalized_to_path(self):
        self.assertEqual(scan_text_refs("[x](a\\b.jpg)"), [("a\\b.jpg", "path")])

    def test_empty_text(self):
        self.assertEqual(scan_text_refs(""), [])
        self.assertEqual(scan_text_refs(None), [])
        self.assertEqual(scan_texts_refs({}), {})

    def test_id_form_both_prefixes(self):
        self.assertIn(("attachment://att_9169d0", "id"),
                      scan_text_refs("[x](attachment://att_9169d0)"))
        self.assertEqual(ref_form("att_9169d0"), "id")


class TestRenameBoundary(unittest.TestCase):
    """改名同步 service 边界。"""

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

    def _node(self, nid=1):
        self.store.raw["nodes"].append({
            "id": nid, "name": "甲", "parent_id": None, "type": "note",
            "order": nid, "attachment_ids": [], "is_encrypted": False,
        })
        self.store.invalidate()

    def _mk(self, rel):
        path = self.att / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")

    def _entry(self, aid, rel):
        self.store.raw.setdefault("attachments", []).append({
            "id": aid, "original_name": rel.split("/")[-1], "node_id": 1,
            "relative_path": rel, "backups": [],
        })
        self.store.persist_nodes()

    def _body(self, nid, text):
        ContentRepo(self.store).save(nid, text)

    def _get(self, nid):
        return ContentRepo(self.store).get(nid)

    def test_rename_image_with_space_filename(self):
        self._node()
        self._mk("甲/截图 2026.png")
        self._entry("att_1", "甲/截图 2026.png")
        self._body(1, "见 ![](截图 2026.png)")
        r = self.linker.apply_sync("att_1", "截图 2026.png", "改名 后.png")
        self.assertEqual(r["changed"], 1)
        self.assertIn("![](改名 后.png)", self._get(1))

    def test_rename_link_with_space_filename(self):
        self._node()
        self._mk("甲/旧 文件.jpg")
        self._entry("att_1", "甲/旧 文件.jpg")
        self._body(1, "[描述](旧 文件.jpg)")
        r = self.linker.apply_sync("att_1", "旧 文件.jpg", "新 文件.jpg")
        self.assertEqual(r["changed"], 1)
        self.assertIn("[描述](新 文件.jpg)", self._get(1))

    def test_rename_new_name_with_paren_uses_bracket(self):
        self._node()
        self._mk("甲/旧.jpg")
        self._entry("att_1", "甲/旧.jpg")
        self._body(1, "[图](旧.jpg)")
        r = self.linker.apply_sync("att_1", "旧.jpg", "新 (2).jpg")
        self.assertEqual(r["changed"], 1)
        self.assertIn("[图](<新 (2).jpg>)", self._get(1))

    def test_rename_no_substring_false_hit(self):
        # 旧.jpg 改名不能碰到 旧.jpg2 的引用
        self._node()
        self._mk("甲/旧.jpg")
        self._mk("甲/旧.jpg2")
        self._entry("att_1", "甲/旧.jpg")
        self._entry("att_2", "甲/旧.jpg2")
        self._body(1, "[a](旧.jpg) 和 [b](旧.jpg2)")
        r = self.linker.apply_sync("att_1", "旧.jpg", "改.jpg")
        self.assertEqual(r["changed"], 1)
        self.assertEqual(self._get(1), "[a](改.jpg) 和 [b](旧.jpg2)")

    def test_rename_idempotent(self):
        # 改完再 apply 同参数，不该重复改写 / 二次加尖括号
        self._node()
        self._mk("甲/旧.jpg")
        self._entry("att_1", "甲/旧.jpg")
        self._body(1, "[a](旧.jpg)")
        r1 = self.linker.apply_sync("att_1", "旧.jpg", "改.jpg")
        r2 = self.linker.apply_sync("att_1", "旧.jpg", "改.jpg")
        self.assertEqual(r1["changed"], 1)
        self.assertEqual(r2["changed"], 0)
        self.assertEqual(self._get(1), "[a](改.jpg)")

    def test_rename_image_and_link_mixed(self):
        self._node()
        self._mk("甲/旧.png")
        self._entry("att_1", "甲/旧.png")
        self._body(1, "图 ![图](旧.png) 链接 [描述](旧.png) id [x](attachment://att_1)")
        r = self.linker.apply_sync("att_1", "旧.png", "新.png")
        self.assertEqual(r["changed"], 2)          # 图片 + 链接各一处，id 不动
        after = self._get(1)
        self.assertIn("![图](新.png)", after)
        self.assertIn("[描述](新.png)", after)
        self.assertIn("[x](attachment://att_1)", after)


if __name__ == "__main__":
    unittest.main()
