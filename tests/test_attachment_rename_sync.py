# -*- coding: utf-8 -*-
"""附件改名的正文同步：走真实端点链路（`attachments_rename` → `apply_sync`）。

线上顺序是「记录先改名、再同步正文」。同步时必须按**改名前**的老名字 / 老路径去扫，
否则一处都命不中——正文里还写着旧名，记录已经是新名，结果就是改完名整篇报
「附件不存在」。这个文件钉的就是这条真实路径（service 层的 `apply_sync` 单测在
`test_attachment_linker.py`，那边 entry 还是旧状态，所以抓不到这个问题）。
"""

from __future__ import annotations

import unittest

from app.api.handlers.attachments import AttachmentsApi
from app.data.repository import ContentRepo
from app.services.attachment_linker import AttachmentLinker
from tests.test_attachment_flow import BaseFlow


class RenameSyncFlow(BaseFlow):
    def setUp(self):
        super().setUp()
        self.add_node(1, "草稿")
        self.mkfile("草稿/华游蛇.jpeg")
        self.add_entry("att_1", "草稿/华游蛇.jpeg", node_id=1)
        self.repo = ContentRepo(self.store)
        self.linker = AttachmentLinker(self.store, self.svc)
        self.api = AttachmentsApi(self.svc, self.ops, {"linker": self.linker})

    def set_body(self, nid: int, body: str) -> None:
        self.repo.save(nid, body)

    def body(self, nid: int = 1) -> str:
        return self.repo.get(nid) or ""

    def rename(self, new_name: str, **params) -> dict:
        res = self.api.rename({"id": "att_1", "name": new_name, **params})
        self.assertTrue(res.get("ok"), res)
        return res["data"]

    # ---- 核心：改完名正文必须跟着走 ----

    def test_bare_name_image_rewritten(self):
        self.set_body(1, "看图：![](华游蛇.jpeg)")
        data = self.rename("11华游蛇.jpeg")
        self.assertEqual(self.body(), "看图：![](11华游蛇.jpeg)")
        self.assertEqual(data["sync"]["changed"], 1)

    def test_path_form_rewritten(self):
        self.set_body(1, "[这张](attachments/草稿/华游蛇.jpeg)")
        self.rename("11华游蛇.jpeg")
        self.assertEqual(self.body(), "[这张](attachments/草稿/11华游蛇.jpeg)")

    def test_id_form_untouched(self):
        self.set_body(1, "[id](attachment://att_1)")
        data = self.rename("11华游蛇.jpeg")
        self.assertEqual(self.body(), "[id](attachment://att_1)")
        self.assertEqual(data["sync"]["changed"], 0)

    def test_old_ref_no_longer_missing(self):
        """用户看到的那一幕：改完名回笔记，「附件不存在」不能出现。"""
        self.set_body(1, "![](华游蛇.jpeg)")
        self.rename("11华游蛇.jpeg")
        self.assertIn("![](11华游蛇.jpeg)", self.body())
        got = self.linker.resolve("11华游蛇.jpeg", 1)
        self.assertEqual(got["state"], "ok")
        self.assertEqual(got["id"], "att_1")
        self.assertEqual(self.linker.resolve("华游蛇.jpeg", 1)["id"], "")

    def test_two_notes_both_rewritten(self):
        self.add_node(2, "另一篇")
        self.set_body(1, "![](华游蛇.jpeg)")
        self.set_body(2, "[看这张](华游蛇.jpeg)")
        data = self.rename("11华游蛇.jpeg")
        self.assertEqual(self.body(1), "![](11华游蛇.jpeg)")
        self.assertEqual(self.body(2), "[看这张](11华游蛇.jpeg)")
        self.assertEqual(data["sync"]["changed"], 2)
        self.assertEqual(sorted(a["node_id"] for a in data["sync"]["affected"]), [1, 2])

    # ---- 预览：改名前的提醒靠它 ----

    def test_preview_counts_what_sync_will_change(self):
        self.set_body(1, "![](华游蛇.jpeg)\n\n[x](attachments/草稿/华游蛇.jpeg)")
        p = self.api.rename_preview({"id": "att_1", "name": "11华游蛇.jpeg"})["data"]
        self.assertTrue(p["ok"])
        self.assertEqual(p["total"], 2)
        self.assertEqual(p["changed"], 2)     # 预览里的 changed 是「将改多少」，不是「已改多少」
        self.assertEqual(p["affected"], [{"node_id": 1, "count": 2}])
        data = self.rename("11华游蛇.jpeg")
        self.assertEqual(data["sync"]["changed"], p["total"])

    def test_preview_same_name_is_noop(self):
        self.set_body(1, "![](华游蛇.jpeg)")
        p = self.api.rename_preview({"id": "att_1", "name": "华游蛇.jpeg"})["data"]
        self.assertEqual((p["changed"], p["total"]), (0, 0))

    # ---- 跳过：同名歧义不改，交给前端提示 ----

    def test_duplicate_name_is_skipped_not_guessed(self):
        self.mkfile("草稿/别处/华游蛇.jpeg")
        self.add_entry("att_2", "草稿/别处/华游蛇.jpeg", node_id=1)
        self.set_body(1, "![](华游蛇.jpeg)")
        data = self.rename("11华游蛇.jpeg")
        self.assertEqual(self.body(), "![](华游蛇.jpeg)")     # 一处都不改
        self.assertEqual(data["sync"]["changed"], 0)
        self.assertTrue(data["sync"]["skipped"])

    def test_sync_off_keeps_body(self):
        self.set_body(1, "![](华游蛇.jpeg)")
        data = self.rename("11华游蛇.jpeg", sync=False)
        self.assertEqual(self.body(), "![](华游蛇.jpeg)")
        self.assertNotIn("sync", data)

    # ---- 围栏与行内代码不碰 ----

    def test_fenced_code_untouched(self):
        body = "正文 ![](华游蛇.jpeg)\n\n```\n![](华游蛇.jpeg)\n```"
        self.set_body(1, body)
        self.rename("11华游蛇.jpeg")
        self.assertEqual(self.body(), "正文 ![](11华游蛇.jpeg)\n\n```\n![](华游蛇.jpeg)\n```")


if __name__ == "__main__":
    unittest.main()
