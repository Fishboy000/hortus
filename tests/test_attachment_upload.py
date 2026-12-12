# -*- coding: utf-8 -*-
"""拖拽导入的上传落点：临时文件搬进节点目录 + 本地 HTTP 上传端点。

浏览器只能拿到 File 字节，端点先流式落临时文件，再由 AttachmentOps 移入附件根。
全部在临时目录里跑，绝不碰真实 attachments。
"""

from __future__ import annotations

import http.client
import json
import secrets
import tempfile
import unittest
from pathlib import Path

from app.config import CONFIG
from app.data.json_store import atomic_write
from app.data.repository import GardenStore
from app.errors import AppError
from app.platform.http_server import WebServer
from app.services.attachment_maintenance import AttachmentMaintenance
from app.services.attachment_ops import AttachmentOps
from app.services.attachment_service import AttachmentService

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


class BaseUpload(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.att_root = root / "attachments"
        self.att_root.mkdir()
        # 测试临时文件要按上传通道的身份落盘（服务侧只认这个身份），
        # 每次跑换一个标记名，免得和并行进程撞车。
        self.tag = f"{secrets.token_hex(4)}"
        self.upload_temps: list[Path] = []
        atomic_write(root / "garden.json", {"nodes": [], "attachments": []})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(root / "garden.json", root / "node_contents.json")
        self.store.load()
        self.add_node(1, "甲")
        self.add_node(2, "乙")
        service = AttachmentService(self.store, self.att_root,
                                    root / "attachments.index.json", {".trash"})
        self.maint = AttachmentMaintenance(service)
        self.service = service
        self.ops = AttachmentOps(self.store, service, self.maint,
                                 {"dup": "({n})", "open_gap": 0.0})

    def tearDown(self):
        for path in self.upload_temps:
            path.unlink(missing_ok=True)
        self.tmp.cleanup()

    def add_node(self, nid: int, name: str) -> None:
        self.store.raw["nodes"].append({
            "id": nid, "name": name, "parent_id": None, "type": "note",
            "order": nid, "attachment_ids": [],
        })
        self.store.invalidate()

    def temp_file(self, label: str, data: bytes = b"hi") -> Path:
        """造一个「上传通道刚落盘」的临时文件：系统临时目录 + CONFIG 前缀。"""
        path = Path(tempfile.gettempdir()) / (
            f"{CONFIG['upload_temp_prefix']}dgtest-{self.tag}-{label}")
        path.write_bytes(data)
        self.upload_temps.append(path)
        return path


class TestImportUpload(BaseUpload):
    def test_moves_temp_into_node_folder(self):
        temp = self.temp_file("照片.png.part", b"hello")
        result = self.ops.import_upload(1, str(temp), "照片.png")
        self.assertFalse(temp.exists())
        self.assertTrue((self.att_root / "甲/照片.png").is_file())
        self.assertEqual(result["name"], "照片.png")
        entry = self.service.index_by_id()[result["id"]]
        self.assertEqual((entry["node_id"], entry["relative_path"]), (1, "甲/照片.png"))

    def test_empty_name_uses_temp_name(self):
        temp = self.temp_file("拖入.pdf")
        result = self.ops.import_upload(1, str(temp), "")
        self.assertEqual(result["name"], temp.name)

    def test_duplicate_name_gets_suffix(self):
        first = self.temp_file("a.part")
        self.ops.import_upload(1, str(first), "同名.png")
        second = self.temp_file("b.part")
        result = self.ops.import_upload(1, str(second), "同名.png")
        self.assertEqual(result["name"], "同名 (2).png")
        self.assertTrue((self.att_root / "甲/同名 (2).png").is_file())

    def test_missing_temp_is_rejected(self):
        with self.assertRaises(AppError):
            self.ops.import_upload(1, str(Path(tempfile.gettempdir()) / (
                f"{CONFIG['upload_temp_prefix']}dgtest-没有.part")), "x.png")

    def test_unknown_node_is_rejected(self):
        temp = self.temp_file("a.part")
        with self.assertRaises(AppError):
            self.ops.import_upload(99, str(temp), "x.png")
        temp.unlink(missing_ok=True)


class FakeUploadApi:
    def __init__(self):
        self.calls = []

    def invoke(self, name, params):
        self.calls.append((name, params))
        data = Path(params["temp"]).read_bytes()
        return {"ok": True, "data": {"name": params["name"], "size": len(data),
                                     "node_id": params["node_id"]}}


class TestUploadEndpoint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = FakeUploadApi()
        cls.server = WebServer(WEB_DIR, "127.0.0.1", 0, api=cls.api)
        cls.server.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()

    def post(self, path: str, body: bytes) -> dict:
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=5)
        try:
            conn.request("POST", path, body=body,
                         headers={"Content-Type": "application/octet-stream"})
            return json.loads(conn.getresponse().read().decode("utf-8"))
        finally:
            conn.close()

    def test_streams_body_and_forwards_temp(self):
        before = len(self.api.calls)
        res = self.post("/upload/attachment?node_id=7&name=%E5%9B%BE.png", b"hello")
        self.assertTrue(res["ok"])
        self.assertEqual(res["data"], {"name": "图.png", "size": 5, "node_id": "7"})
        name, params = self.api.calls[before]
        self.assertEqual(name, "attachments_import_upload")
        self.assertFalse(Path(params["temp"]).exists())

    def test_zero_byte_file_is_accepted(self):
        """0 字节是合法文件（刚建的空文件、被清空过的日志），不能当成坏请求。

        HTTP 层分不清「空文件」和「空请求」：两者都是 Content-Length: 0。
        取舍是收下——拖入空文件是真实操作，而真坏请求（没长度头 / 非数字 /
        负数）另有专门用例管。"""
        before = len(self.api.calls)
        res = self.post("/upload/attachment?node_id=7&name=empty.txt", b"")
        self.assertTrue(res["ok"])
        self.assertEqual(res["data"]["size"], 0)
        name, params = self.api.calls[before]
        self.assertEqual(name, "attachments_import_upload")
        self.assertFalse(Path(params["temp"]).exists(), "临时文件照常清掉")


if __name__ == "__main__":
    unittest.main()
