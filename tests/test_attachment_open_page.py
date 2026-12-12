# -*- coding: utf-8 -*-
"""附件里的网页（.html）在软件内置浏览器里打开，不再弹外部浏览器窗口。

链路两端各管一半，这里一起钉：

  1. 后端：`AttachmentOps.open(in_app=True)` 认出网页类后缀 → 不拉系统程序，
     只回 `web_url`（`file:///...`，中文与 `#` 都编码过）。
  2. 宿主闸门：这条 `web_url` 必须过得了 `browser_url.openable`，否则宿主会
     按「地址不认识」静默丢掉——表现是点了附件什么都不发生，且日志只有一行 warning。

`in_app=False` 那条路必须还在：Edge 应用窗口与普通浏览器没有内置浏览器，
网页只能交系统默认浏览器（老行为，别为了新路径把它弄丢）。
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.core import attachment_kind
from app.errors import DENIED, RATE_LIMITED, AppError
from app.platform.browser_url import local_page, openable
from app.services import attachment_ops as ops_mod
from app.services.attachment_ops import AttachmentOps


class TestPageSuffix(unittest.TestCase):
    """core 与 platform 两份后缀集合必须同口径（platform 不许 import core）。"""

    def test_recognised(self):
        for suffix in ("html", ".html", "HTML", " htm ", "xhtml", "shtml"):
            self.assertTrue(attachment_kind.is_page(suffix), suffix)

    def test_not_a_page(self):
        for suffix in ("", None, "pdf", ".md", "htmlx", "txt"):
            self.assertFalse(attachment_kind.is_page(suffix), suffix)

    def test_platform_gate_agrees(self):
        # 名单分家是为了分层：这里保证两边不会悄悄漂开
        self.assertEqual(attachment_kind.PAGE_SUFFIXES,
                         {"html", "htm", "xhtml", "shtml"})


class TestOpenInApp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.att = self.root / "attachments" / "甲"
        self.att.mkdir(parents=True)

    def _ops(self, gap: float = 0.0) -> AttachmentOps:
        """只测 open 的分支，所以绕开整库装配：给它一条记录 + 一个真文件。"""
        ops = AttachmentOps.__new__(AttachmentOps)
        ops.deny = {"exe", "bat", "ps1"}
        ops.open_gap = gap
        ops._opened = {}
        return ops

    def _file(self, name: str, text: str = "<p>x</p>") -> Path:
        path = self.att / name
        path.write_text(text, encoding="utf-8")
        return path

    def _open(self, ops: AttachmentOps, path: Path, in_app: bool):
        with mock.patch.object(ops, "_safe", return_value=path), \
                mock.patch.object(ops_mod, "probe_readable", return_value=""), \
                mock.patch.object(ops_mod, "_launch") as launch:
            res = ops.open("att_x", in_app)
        return res, launch

    def test_page_in_app_returns_url_without_launch(self):
        path = self._file("示例网页 #1.html")
        res, launch = self._open(self._ops(), path, True)
        self.assertTrue(res["opened"])
        self.assertEqual(res["name"], "示例网页 #1.html")
        self.assertTrue(res["web_url"].startswith("file:///"))
        launch.assert_not_called()                     # 不许再弹一个 Edge 窗口

    def test_url_passes_host_gate(self):
        """回给前端的地址必须过得了宿主闸门，否则点了等于没点。"""
        path = self._file("示例网页.html")
        res, _ = self._open(self._ops(), path, True)
        self.assertTrue(local_page(res["web_url"]))
        self.assertTrue(openable(res["web_url"]))

    def test_url_encodes_hash_and_space(self):
        path = self._file("a b #1.html")
        res, _ = self._open(self._ops(), path, True)
        self.assertIn("%23", res["web_url"])           # `#` 不编码会被当成锚点
        self.assertTrue(local_page(res["web_url"]))

    def test_page_without_in_app_launches_system(self):
        path = self._file("示例网页.html")
        res, launch = self._open(self._ops(), path, False)
        self.assertNotIn("web_url", res)
        self.assertEqual(launch.call_count, 1)         # Edge 应用窗口 / 普通浏览器仍靠它

    def test_other_suffix_still_launches_even_in_app(self):
        path = self._file("报告.pdf", "%PDF-1.4")
        res, launch = self._open(self._ops(), path, True)
        self.assertNotIn("web_url", res)
        self.assertEqual(launch.call_count, 1)         # PDF 交给系统阅读器，不进浏览器

    def test_deny_suffix_wins_over_in_app(self):
        path = self._file("装点什么.exe", "MZ")
        ops = self._ops()
        with mock.patch.object(ops, "_safe", return_value=path):
            with self.assertRaises(AppError) as ctx:
                ops.open("att_x", True)
        self.assertEqual(ctx.exception.code, DENIED)

    def test_throttle_applies_to_page_branch(self):
        """网页那条路也不能攒出一堆同页标签：重复点仍按原口径拒。"""
        path = self._file("示例网页.html")
        ops = self._ops(gap=5.0)
        self._open(ops, path, True)
        with mock.patch.object(ops, "_safe", return_value=path), \
                mock.patch.object(ops_mod, "probe_readable", return_value=""):
            with self.assertRaises(AppError) as ctx:
                ops.open("att_x", True)
        self.assertEqual(ctx.exception.code, RATE_LIMITED)


class TestRealAttachmentHtml(unittest.TestCase):
    """不打桩的整条：真临时库 → 真附件记录 → `open(in_app=True)`。

    上面那组用 `_safe` 的 mock 只钉分支；这里换成真服务栈，防的是
    「`web_url` 由路径算错」（例如拿到相对路径，`as_uri()` 直接抛 ValueError）。
    """

    def setUp(self):
        import tempfile
        from app.data.json_store import atomic_write
        from app.data.repository import GardenStore
        from app.services.attachment_maintenance import AttachmentMaintenance
        from app.services.attachment_service import AttachmentService

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.att_root = root / "attachments"
        folder = self.att_root / "甲"
        folder.mkdir(parents=True)
        (folder / "示例网页.html").write_text("<p>x</p>", encoding="utf-8")
        atomic_write(root / "garden.json", {"nodes": [], "attachments": []})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(root / "garden.json", root / "node_contents.json")
        self.store.load()
        self.svc = AttachmentService(self.store, self.att_root, root / "idx.json", {".trash"})
        self.store.raw["nodes"].append({"id": 1, "name": "甲", "parent_id": None,
                                        "type": "note", "order": 1, "attachment_ids": ["att_web"]})
        self.store.raw["attachments"].append({
            "id": "att_web", "relative_path": "甲/示例网页.html", "original_name": "示例网页.html",
            "node_id": 1, "source_node_id": None, "backups": []})
        self.store.invalidate()
        self.ops = AttachmentOps(self.store, self.svc, AttachmentMaintenance(self.svc),
                                 {"deny_suffixes": ["exe"], "open_gap": 0.0, "dup": "({n})"})

    def test_returns_navigable_url(self):
        with mock.patch.object(ops_mod, "_launch") as launch:
            res = self.ops.open("att_web", True)
        launch.assert_not_called()
        self.assertEqual(res["name"], "示例网页.html")
        self.assertTrue(local_page(res["web_url"]), res["web_url"])
        self.assertIs(openable(res["web_url"]), True)

    def test_default_path_still_launches(self):
        """不带 in_app 的老调用方（Edge 应用窗口 / 普通浏览器）行为不变。"""
        with mock.patch.object(ops_mod, "_launch") as launch:
            res = self.ops.open("att_web")
        self.assertEqual(launch.call_count, 1)
        self.assertNotIn("web_url", res)


class TestHandlerPassesFlag(unittest.TestCase):
    def test_in_app_forwarded(self):
        from app.api.handlers.attachments import AttachmentsApi
        ops = mock.Mock()
        ops.open.return_value = {"opened": True}
        api = AttachmentsApi(service=None, ops=ops)
        api.open({"ref": "att_x", "in_app": True})
        self.assertEqual(ops.open.call_args.args, ("att_x", True))

    def test_defaults_to_false(self):
        from app.api.handlers.attachments import AttachmentsApi
        ops = mock.Mock()
        ops.open.return_value = {"opened": True}
        AttachmentsApi(service=None, ops=ops).open({"ref": "att_x"})
        self.assertEqual(ops.open.call_args.args, ("att_x", False))


if __name__ == "__main__":
    unittest.main()
