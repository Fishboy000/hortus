# -*- coding: utf-8 -*-
"""附件改名的边界：真实用法里那些「名字不是规规矩矩一个文件名」的情况。

这个文件专门压改名同步的**边界**，每条都对应一种真实操作：
  - 名字里带 Windows 不认的字符（用户从网页 / 聊天记录里粘过来的标题）；
  - 只改大小写、改回原名、改到同名撞车；
  - 附件先被移动过（正文里还写着旧目录）、正文里名字大小写与记录不同；
  - 名字含 `)`、尖括号写法、围栏代码里的同名引用；
  - 加密笔记：扫不到正文，不能假装改过，也不能把全部加密笔记都算成「跳过」。
"""

from __future__ import annotations

import unittest

from app.api.handlers.attachments import AttachmentsApi
from app.data.repository import ContentRepo
from app.services.attachment_linker import AttachmentLinker
from tests.test_attachment_flow import BaseFlow


class RenameEdge(BaseFlow):
    def setUp(self):
        super().setUp()
        self.add_node(1, "草稿")
        self.mkfile("草稿/华游蛇.jpeg")
        self.add_entry("att_1", "草稿/华游蛇.jpeg", node_id=1)
        self.repo = ContentRepo(self.store)
        self.linker = AttachmentLinker(self.store, self.svc)
        self.api = AttachmentsApi(self.svc, self.ops, {"linker": self.linker})

    # ---- 工具 ----
    def body(self, nid: int = 1) -> str:
        return self.repo.get(nid) or ""

    def set_body(self, text: str, nid: int = 1) -> None:
        self.repo.save(nid, text)

    def rename(self, new_name: str, **params) -> dict:
        res = self.api.rename({"id": "att_1", "name": new_name, **params})
        self.assertTrue(res.get("ok"), res)
        return res["data"]

    def rename_error(self, new_name: str) -> dict:
        res = self.api.rename({"id": "att_1", "name": new_name})
        self.assertFalse(res.get("ok"), res)
        return res["error"]["code"]

    def preview(self, new_name: str) -> dict:
        res = self.api.rename_preview({"id": "att_1", "name": new_name})
        self.assertTrue(res.get("ok"), res)
        return res["data"]

    def resolves(self, ref: str) -> bool:
        return bool(self.linker.resolve(ref, 1).get("id"))

    # ---- 名字被消毒：正文必须跟着消毒后的名字走 ----
    def test_illegal_chars_in_new_name_sync_to_sanitized(self):
        """用户粘一个带 `:` 的标题进来，磁盘上是 `a_b.jpg`，正文不能写成 `a:b.jpg`。"""
        self.set_body("![](华游蛇.jpeg)")
        data = self.rename("11:华游蛇.jpeg")
        final = data["name"]
        self.assertNotIn(":", final)                       # 落盘前已消毒
        self.assertIn(f"![]({final})", self.body())        # 正文写的是**消毒后**的名字
        self.assertTrue(self.resolves(final), self.body())

    def test_trailing_space_name(self):
        """粘贴常带尾随空格：磁盘存的是去空格的名字，正文不能留着空格。"""
        self.set_body("[看](华游蛇.jpeg)")
        data = self.rename("11华游蛇.jpeg ")
        self.assertEqual(data["name"], "11华游蛇.jpeg")
        self.assertIn("[看](11华游蛇.jpeg)", self.body())
        self.assertTrue(self.resolves("11华游蛇.jpeg"), self.body())

    def test_trailing_dot_name(self):
        """Windows 会吃掉结尾的点：`x.jpg.` 落盘变成 `x.jpg`。"""
        self.set_body("![](华游蛇.jpeg)")
        data = self.rename("11华游蛇.jpeg.")
        self.assertEqual(data["name"], "11华游蛇.jpeg")
        self.assertIn("![](11华游蛇.jpeg)", self.body())

    # ---- 大小写与原地改名 ----
    def test_case_only_rename_rewrites_body(self):
        """Windows 不区分大小写，但正文里写的是旧的大小写，得跟着改。"""
        self.set_body("![](华游蛇.jpeg)")
        data = self.rename("11华游蛇.JPEG")
        self.assertEqual(data["name"], "11华游蛇.JPEG")
        self.assertIn("![](11华游蛇.JPEG)", self.body())
        self.assertTrue(self.resolves("11华游蛇.JPEG"))

    def test_body_case_differs_from_record(self):
        """正文里写 `华游蛇.JPEG`、记录是 `.jpeg`（读侧按 casefold 能认）。
        改名时也必须认出来，否则改完这条引用就没人管了。"""
        self.set_body("![](华游蛇.JPEG)")
        self.rename("11华游蛇.jpeg")
        self.assertIn("11华游蛇", self.body())
        self.assertTrue(self.resolves("11华游蛇.jpeg"), self.body())

    def test_same_name_is_noop(self):
        self.set_body("![](华游蛇.jpeg)")
        data = self.rename("华游蛇.jpeg")
        self.assertFalse(data["changed"])
        self.assertNotIn("sync", data)
        self.assertEqual(self.body(), "![](华游蛇.jpeg)")

    def test_rename_back_restores_refs(self):
        """改错了再改回来：正文也要跟着回来，不能停在中间那个名字。"""
        self.set_body("![](华游蛇.jpeg)")
        self.rename("11华游蛇.jpeg")
        self.assertIn("![](11华游蛇.jpeg)", self.body())
        self.rename("华游蛇.jpeg")
        self.assertIn("![](华游蛇.jpeg)", self.body())
        self.assertTrue(self.resolves("华游蛇.jpeg"))

    # ---- 撞名 / 缺文件：不许动正文 ----
    def test_collision_rejected_and_body_kept(self):
        self.mkfile("草稿/已有.jpeg")
        self.set_body("![](华游蛇.jpeg)")
        self.assertEqual(self.rename_error("已有.jpeg"), "INVALID_ARG")
        self.assertEqual(self.body(), "![](华游蛇.jpeg)")

    def test_missing_file_rejected(self):
        (self.att_root / "草稿" / "华游蛇.jpeg").unlink()
        self.set_body("![](华游蛇.jpeg)")
        self.assertEqual(self.rename_error("11华游蛇.jpeg"), "ATTACHMENT_NOT_FOUND")
        self.assertEqual(self.body(), "![](华游蛇.jpeg)")

    # ---- 先移动、后改名：正文里的旧目录 ----
    def test_moved_then_renamed_fixes_path_ref(self):
        """移动不改正文（靠读侧 basename 兜底），接着改名时这条路径两段都旧了。
        改名同步必须能认出来并改成真实位置，否则改完直接「附件不存在」。"""
        self.add_node(2, "另一篇")
        self.set_body("[看](attachments/草稿/华游蛇.jpeg)")
        self.ops.move("att_1", 2)
        self.rename("11华游蛇.jpeg")
        self.assertTrue(self.resolves("11华游蛇.jpeg"))
        self.assertNotIn("华游蛇.jpeg", self.body().replace("11华游蛇.jpeg", ""))

    # ---- 名字里带括号 / 尖括号写法 ----
    def test_paren_name_written_as_angle(self):
        self.mkfile("草稿/华游蛇 (2).jpeg")
        self.add_entry("att_2", "草稿/华游蛇 (2).jpeg", node_id=1)
        self.set_body("![](<华游蛇 (2).jpeg>)")
        self.api.rename({"id": "att_2", "name": "11华游蛇 (2).jpeg"})
        self.assertIn("<11华游蛇 (2).jpeg>", self.body())
        self.assertTrue(self.resolves("11华游蛇 (2).jpeg"))

    def test_new_name_with_paren_is_wrapped(self):
        """新名字含 `)`：不加尖括号的话 `![](x (2).jpeg)` 会被解析成半个 dest。"""
        self.set_body("![](华游蛇.jpeg)")
        self.rename("11华游蛇 (2).jpeg")
        self.assertIn("(<11华游蛇 (2).jpeg>)", self.body())
        self.assertTrue(self.resolves("11华游蛇 (2).jpeg"))

    # ---- 反斜杠 / ./ 前缀这类老写法 ----
    def test_backslash_path_rewritten(self):
        self.set_body("![](attachments\\草稿\\华游蛇.jpeg)")
        self.rename("11华游蛇.jpeg")
        self.assertIn("attachments/草稿/11华游蛇.jpeg", self.body())
        self.assertTrue(self.resolves("attachments/草稿/11华游蛇.jpeg"))

    def test_dot_slash_path_rewritten(self):
        self.set_body("![](./attachments/草稿/华游蛇.jpeg)")
        self.rename("11华游蛇.jpeg")
        self.assertIn("attachments/草稿/11华游蛇.jpeg", self.body())
        self.assertTrue(self.resolves("attachments/草稿/11华游蛇.jpeg"))

    def test_name_with_brackets(self):
        self.set_body("![](华游蛇.jpeg)")
        self.rename("11[草稿]华游蛇.jpeg")
        self.assertIn("11[草稿]华游蛇.jpeg", self.body())
        self.assertTrue(self.resolves("11[草稿]华游蛇.jpeg"))

    # ---- 引用形式：id 不动、围栏不动 ----
    def test_id_form_untouched_and_still_opens(self):
        self.set_body("[看](attachment://att_1)")
        data = self.rename("11华游蛇.jpeg")
        self.assertEqual(data["sync"]["changed"], 0)
        self.assertEqual(self.body(), "[看](attachment://att_1)")
        self.assertTrue(self.resolves("attachment://att_1"))

    def test_fenced_ref_kept(self):
        body = "![](华游蛇.jpeg)\n\n```\n![](华游蛇.jpeg)\n```\n"
        self.set_body(body)
        self.rename("11华游蛇.jpeg")
        self.assertIn("![](11华游蛇.jpeg)\n\n```\n![](华游蛇.jpeg)", self.body())

    # ---- 歧义：同名两条，不许猜 ----
    def test_ambiguous_name_skipped(self):
        self.mkfile("草稿/别处/华游蛇.jpeg")
        self.add_entry("att_2", "草稿/别处/华游蛇.jpeg", node_id=1)
        self.set_body("![](华游蛇.jpeg)")
        data = self.rename("11华游蛇.jpeg")
        self.assertEqual(data["sync"]["changed"], 0)
        self.assertTrue(data["sync"]["skipped"])
        self.assertEqual(self.body(), "![](华游蛇.jpeg)")

    # ---- 加密笔记：不算「改了」，也不该把全库加密笔记都报成跳过 ----
    def test_encrypted_nodes_reported_without_fake_count(self):
        """加密笔记的正文扫不到：要提一句「无法检查」，但不能编出「几处」。"""
        self.add_node(3, "私密")
        self.store.raw["nodes"][-1]["is_encrypted"] = True
        self.store.invalidate()
        self.set_body("![](华游蛇.jpeg)")
        p = self.preview("11华游蛇.jpeg")
        enc = [r for r in p["skipped"] if r["reason"] == "encrypted"]
        self.assertEqual([r["node_id"] for r in enc], [3])
        self.assertEqual(enc[0]["count"], 0)

    # ---- 预览与真实改写口径一致 ----
    def test_preview_total_equals_sync_changed(self):
        self.add_node(2, "第二篇")
        self.set_body("![](华游蛇.jpeg)\n\n[x](attachments/草稿/华游蛇.jpeg)", 1)
        self.set_body("[y](<华游蛇.jpeg>)", 2)
        p = self.preview("11华游蛇.jpeg")
        data = self.rename("11华游蛇.jpeg")
        self.assertEqual(p["total"], data["sync"]["changed"])
        self.assertEqual(sorted(r["node_id"] for r in p["affected"]),
                         sorted(r["node_id"] for r in data["sync"]["affected"]))


if __name__ == "__main__":
    unittest.main()


class RenameNameClash(BaseFlow):
    """新名字与库里另一条附件同名：裸名引用会变成歧义，改完就点不开了。"""

    def setUp(self):
        super().setUp()
        self.add_node(1, "草稿")
        self.add_node(2, "另一篇")
        self.mkfile("草稿/华游蛇.jpeg")
        self.mkfile("另一篇/风景.jpeg")
        self.add_entry("att_1", "草稿/华游蛇.jpeg", node_id=1)
        self.add_entry("att_2", "另一篇/风景.jpeg", node_id=2)
        self.repo = ContentRepo(self.store)
        self.linker = AttachmentLinker(self.store, self.svc)
        self.api = AttachmentsApi(self.svc, self.ops, {"linker": self.linker})

    def test_text_refs_not_borrowed_by_same_name_sibling(self):
        """两条同名（不同目录）时，路径里写的是甲目录，不能把这条算给乙。"""
        self.mkfile("草稿/同名.jpeg")
        self.mkfile("另一篇/同名.jpeg")
        self.add_entry("att_3", "草稿/同名.jpeg", node_id=1)
        self.add_entry("att_4", "另一篇/同名.jpeg", node_id=2)
        self.add_node(3, "引用方")
        self.repo.save(3, "![](attachments/草稿/同名.jpeg)")
        self.assertEqual([r["node_id"] for r in self.linker.text_refs("att_3")], [3])
        self.assertEqual(self.linker.text_refs("att_4"), [])

    def test_bare_name_ref_still_opens_after_clashing_rename(self):
        """别的笔记里用裸名引用它：改名撞上另一条同名附件后，read 侧会判成歧义。"""
        self.add_node(3, "引用方")
        self.repo.save(3, "[看这张](华游蛇.jpeg)")
        preview = self.api.rename_preview({"id": "att_1", "name": "风景.jpeg"})["data"]
        self.assertEqual(preview["name_taken"], 1)          # 提醒「撞名了」
        res = self.api.rename({"id": "att_1", "name": "风景.jpeg"})
        self.assertTrue(res.get("ok"), res)
        body = self.repo.get(3) or ""
        self.assertIn("attachments/草稿/风景.jpeg", body)     # 裸名改写成路径，读侧才唯一
        got = self.linker.resolve(body[body.index("](") + 2:-1], 3)
        self.assertEqual(got["id"], "att_1", (body, got))
        self.assertFalse(got["ambiguous"], (body, got))
