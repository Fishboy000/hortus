# -*- coding: utf-8 -*-
"""「文件在、但打不开」的两条路径：HTTP 输出与系统打开。

真实场景（2026-11-04，用户报「插入的图片和链接打不开」）：legacy 目录里有 4 个文件
的 NTFS ACL 对当前账户拒读。`Path.exists()` / `stat()` / `is_file()` 全都成功，只有
真去 read 才抛 PermissionError。于是两处都出问题：

  HTTP：旧实现先发 200 头再 open，浏览器收到「Content-Length: 148414、实收 0 字节」
        ——正文里就是一张破图，服务端还甩一段 traceback，两边都看不出真原因。
  打开：交给 os.startfile 后那边静默失败，页面表现是「点了没反应」，日志空白。

两类用例都在临时目录里跑，不碰真实 attachments（17GB 家当）。
"""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.api.handlers.attachments import AttachmentsApi
from app.data.attachment_files import move_file, probe_readable
from app.data.json_store import atomic_write
from app.data.repository import GardenStore
from app.errors import AppError
from app.platform import http_files
from app.services.attachment_maintenance import AttachmentMaintenance
from app.services.attachment_ops import AttachmentOps
from app.services.attachment_service import AttachmentService


class _FakeHandler:
    def __init__(self):
        self.headers = {}
        self.wfile = io.BytesIO()
        self.status = None
        self.payload = None
        self.sent = {}

    def send_response(self, code):
        self.status = code

    def send_header(self, key, value):
        self.sent.setdefault(key, []).append(value)

    def end_headers(self):
        pass

    def send_error(self, code, message=None):
        self.status = code

    def _send_json(self, payload, status=200):
        self.status = status
        self.payload = payload


class TestSendFileErrors(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.file = self.root / "晚霞.jpeg"
        self.file.write_bytes(b"x" * 2048)

    def test_readable_file_streams_whole_body(self):
        h = _FakeHandler()
        http_files.send_file(h, self.file, "private")
        self.assertEqual(h.status, 200)
        self.assertEqual(h.sent["Content-Length"], ["2048"])
        self.assertEqual(len(h.wfile.getvalue()), 2048)

    def test_permission_denied_is_403_not_truncated_200(self):
        h = _FakeHandler()
        with mock.patch.object(http_files, "_open_read",
                               side_effect=PermissionError(13, "拒绝访问")):
            http_files.send_file(h, self.file, "private", "晚霞.jpeg")
        self.assertEqual(h.status, 403)
        self.assertIsNone(h.sent.get("Content-Length"))     # 一个响应头都没发
        self.assertEqual(h.wfile.getvalue(), b"")
        self.assertEqual(h.payload["error"]["code"], "FORBIDDEN")
        self.assertIn("无读取权限", h.payload["error"]["message"])

    def test_other_oserror_is_404(self):
        h = _FakeHandler()
        with mock.patch.object(http_files, "_open_read",
                               side_effect=FileNotFoundError(2, "没了")):
            http_files.send_file(h, self.file, "private", "晚霞.jpeg")
        self.assertEqual(h.status, 404)
        self.assertEqual(h.payload["error"]["code"], "NOT_FOUND")

    def test_missing_stat_still_404(self):
        h = _FakeHandler()
        http_files.send_file(h, self.root / "不存在.jpg", "private")
        self.assertEqual(h.status, 404)


class TestOpenUnreadable(unittest.TestCase):
    """ACL 拒读的文件：open 要给准话，不能把静默失败丢给 startfile。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.att_root = root / "attachments"
        self.att_root.mkdir()
        atomic_write(root / "garden.json", {"nodes": [], "attachments": []})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(root / "garden.json", root / "node_contents.json")
        self.store.load()
        self.svc = AttachmentService(self.store, self.att_root, root / "idx.json", {".trash"})
        options = {"deny_suffixes": ["exe"], "open_gap": 0.0, "dup": "({n})"}
        self.ops = AttachmentOps(self.store, self.svc, AttachmentMaintenance(self.svc), options)
        self.store.raw["nodes"].append({"id": 1, "name": "甲", "parent_id": None,
                                        "type": "note", "order": 1, "attachment_ids": []})
        self.store.invalidate()

    def add(self, eid: str, name: str) -> None:
        rel = f"甲/{name}"
        path = self.att_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x", encoding="utf-8")
        self.store.raw["attachments"].append({
            "id": eid, "relative_path": rel, "original_name": name,
            "node_id": 1, "source_node_id": None, "backups": []})

    def test_permission_denied_raises_denied(self):
        self.add("att_a", "a.jpg")
        with mock.patch("app.services.attachment_ops.probe_readable",
                        return_value="无读取权限（系统拒绝当前账户读取）"):
            with self.assertRaises(AppError) as ctx:
                self.ops.open("att_a")
        self.assertEqual(ctx.exception.code, "DENIED")
        self.assertIn("无读取权限", str(ctx.exception))

    def test_readable_file_still_launches(self):
        self.add("att_a", "a.jpg")
        with mock.patch("app.services.attachment_ops._launch") as launch:
            res = self.ops.open("att_a")
        self.assertTrue(res["opened"])
        self.assertEqual(launch.call_count, 1)

    def test_deny_suffix_still_wins_over_probe(self):
        self.add("att_e", "a.exe")
        with mock.patch("app.services.attachment_ops.probe_readable") as probe:
            with self.assertRaises(AppError) as ctx:
                self.ops.open("att_e")
        self.assertEqual(ctx.exception.code, "DENIED")
        probe.assert_not_called()

    def test_externally_deleted_file_is_reported_missing(self):
        """用户在系统里删掉文件后缓存还记着它：不能把旧路径交给 startfile。"""
        self.add("att_gone", "gone.jpg")
        with mock.patch("app.services.attachment_ops._launch") as launch:
            self.ops.open("att_gone")                  # 命中缓存，记下「存在」
            (self.att_root / "甲/gone.jpg").unlink()
            with self.assertRaises(AppError) as ctx:
                self.ops.open("att_gone")
        self.assertEqual(ctx.exception.code, "ATTACHMENT_NOT_FOUND")
        self.assertIn("不可用", str(ctx.exception))
        self.assertEqual(launch.call_count, 1)         # 第二次没再走系统打开

    def test_startfile_failure_is_business_error(self):
        self.add("att_a", "a.jpg")
        with mock.patch("app.services.attachment_ops.os.startfile",
                        side_effect=FileNotFoundError(2, "系统找不到指定的文件")):
            with self.assertRaises(AppError) as ctx:
                self.ops.open("att_a")
        self.assertEqual(ctx.exception.code, "ATTACHMENT_NOT_FOUND")
        self.assertIn("系统打不开", str(ctx.exception))

    def test_external_delete_blocks_rename(self):
        """改名前外部删了原件：不能再把缓存里的旧路径交给 move_file。"""
        self.add("att_a", "a.jpg")
        self.svc.file_for("attachment://att_a", strict=True)   # 预热缓存
        (self.att_root / "甲/a.jpg").unlink()
        with self.assertRaises(AppError) as ctx:
            self.ops.rename("att_a", "b.jpg")
        self.assertEqual(ctx.exception.code, "ATTACHMENT_NOT_FOUND")

    def test_external_delete_blocks_move(self):
        self.add("att_a", "a.jpg")
        self.store.raw["nodes"].append({"id": 2, "name": "乙", "parent_id": None,
                                        "type": "note", "order": 2, "attachment_ids": []})
        self.store.invalidate()
        self.svc.file_for("attachment://att_a", strict=True)   # 预热缓存
        (self.att_root / "甲/a.jpg").unlink()
        with self.assertRaises(AppError) as ctx:
            self.ops.move("att_a", 2)
        self.assertEqual(ctx.exception.code, "ATTACHMENT_NOT_FOUND")

    def test_reveal_failure_is_business_error(self):
        self.add("att_a", "a.jpg")
        self.ops._reveal = lambda path: False       # 平台层自己吞 OSError，返 False 就是没打开
        with self.assertRaises(AppError) as ctx:
            self.ops.reveal("att_a")
        self.assertEqual(ctx.exception.code, "NOT_FOUND")
        self.assertIn("定位窗口", str(ctx.exception))

    def test_reveal_without_platform_hook(self):
        self.add("att_a", "a.jpg")
        with self.assertRaises(AppError) as ctx:
            self.ops.reveal("att_a")               # options 里没注入 reveal
        self.assertEqual(ctx.exception.code, "NOT_FOUND")

    def test_reveal_passes_absolute_path_to_platform(self):
        self.add("att_a", "a.jpg")
        hits = []
        self.ops._reveal = lambda path: hits.append(path) or True
        self.assertEqual(self.ops.reveal("att_a"), {"revealed": True, "name": "a.jpg"})
        self.assertEqual(hits, [(self.att_root / "甲/a.jpg").resolve()])

    def test_move_file_lost_source_is_business_error(self):
        """replace 失败后又发现源没了：TOCTOU 也要给人话，不能二次抛 OSError。"""
        src = self.att_root / "甲/a.jpg"
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text("x")
        with mock.patch("app.data.attachment_files.os.replace",
                        side_effect=OSError("短暂占用")):
            src.unlink()
            with self.assertRaises(AppError) as ctx:
                move_file(src, self.att_root / "乙/b.jpg")
        self.assertEqual(ctx.exception.code, "ATTACHMENT_NOT_FOUND")

    def test_unwritable_folder_is_business_error(self):
        src = Path(self.tmp.name) / "待导入.jpg"
        src.write_text("x")
        with mock.patch("app.services.attachment_ops.Path.mkdir",
                        side_effect=OSError("磁盘只读")):
            with self.assertRaises(AppError) as ctx:
                self.ops.import_file(1, str(src))
        self.assertEqual(ctx.exception.code, "DENIED")
        self.assertIn("不可写", str(ctx.exception))

    def test_resolve_reports_stale_missing(self):
        self.add("att_a", "a.jpg")
        self.svc.file_for("attachment://att_a")        # 预热缓存
        (self.att_root / "甲/a.jpg").unlink()
        result = AttachmentsApi(self.svc).resolve({"ref": "att_a"})
        self.assertTrue(result["ok"])
        self.assertFalse(result["data"]["exists"])
        self.assertEqual(result["data"]["state"], "missing")

    def test_probe_passes_readable_and_missing(self):
        self.add("att_a", "a.jpg")
        self.assertEqual(probe_readable(self.att_root / "甲/a.jpg"), "")
        self.assertEqual(probe_readable(self.att_root / "没有这个.jpg"), "")


if __name__ == "__main__":
    unittest.main()
