"""导出服务：单节点 / 多节点 / 附件复制与文件名边界。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.api.handlers.export import ExportApi
from app.core.export_names import safe_name, unique_dir, unique_names
from app.core.models import TYPE_FOLDER, TYPE_NOTE, Node
from app.services.export_service import ExportService


class _Nodes:
    def __init__(self, nodes):
        self._nodes = {node.id: node for node in nodes}

    def all(self):
        return list(self._nodes.values())

    def get(self, node_id):
        return self._nodes[int(node_id)]


class _Contents:
    def __init__(self, texts):
        self.texts = texts

    def get_record(self, node_id):
        item = self.texts.get(int(node_id))
        if item is None:
            return "", False
        return item


class _Encryption:
    def __init__(self, unlocked=True):
        self._unlocked = unlocked

    def unlocked(self):
        return self._unlocked

    def decrypt(self, token):
        return f"解密:{token}"


class _Attachments:
    def __init__(self, entries, paths):
        self._entries = entries
        self._paths = paths

    def entries(self):
        return list(self._entries)

    def file_for(self, ref, strict=False):
        return self._paths.get(ref), ("ok" if ref in self._paths else "missing")


class ExportNamesTest(unittest.TestCase):
    def test_safe_name_strips_windows_invalid_chars(self):
        self.assertEqual(safe_name('a/b:c*?"<>|'), "a_b_c______")
        self.assertEqual(safe_name("  ..  "), "未命名")
        self.assertEqual(safe_name("CON"), "_CON")
        # 设备名带后缀同样打不开：CON.txt / COM1.tar.gz 也要加前缀
        self.assertEqual(safe_name("CON.txt"), "_CON.txt")
        self.assertEqual(safe_name("com1.md"), "_com1.md")
        self.assertEqual(safe_name("COM1.tar.gz"), "_COM1.tar.gz")
        self.assertEqual(safe_name("CON .txt"), "_CON .txt")
        self.assertEqual(safe_name(".CON"), ".CON")
        self.assertEqual(safe_name("x" * 120), "x" * 80)

    def test_unique_names_is_case_insensitive(self):
        self.assertEqual(unique_names(["A", "a", "a", "attachments"],
                                      reserved=("attachments",)),
                         ["A", "a (2)", "a (3)", "attachments (2)"])

    def test_unique_dir_keeps_dots(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "v1.2"
            base.mkdir()
            found = unique_dir(base, lambda path: path.exists())
            self.assertEqual(found.name, "v1.2 (2)")


class ExportServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.attach_root = self.root / "attachments"
        self.attach_root.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def _nodes(self):
        return _Nodes([
            Node(1, "项目/资料", type=TYPE_FOLDER, order=0),
            Node(2, "笔记: A", parent_id=1, type=TYPE_NOTE, order=1),
            Node(3, "素材", parent_id=1, type=TYPE_FOLDER, order=2),
            Node(4, "空笔记", parent_id=1, type=TYPE_NOTE, order=3),
            Node(5, "子笔记", parent_id=3, type=TYPE_NOTE, order=0),
        ])

    def _service(self, texts=None, entries=None, paths=None, encryption=None):
        texts = texts or {
            1: ("# 根正文\n", False),
            2: ("正文 A", False),
            3: ("", False),
            4: ("   ", False),
            5: ("子正文", False),
        }
        entries = entries or []
        paths = paths or {}
        return ExportService(_Nodes(self._nodes().all()), _Contents(texts),
                             _Attachments(entries, paths),
                             {"encryption": encryption,
                              "default_dir": str(self.root / "exports")})

    def test_single_node_exports_named_markdown_only(self):
        svc = self._service()
        out = svc.export_nodes([2], str(self.root / "out"))
        target = Path(out["path"])
        self.assertEqual((target / "笔记_ A.md").read_text(encoding="utf-8"), "正文 A")
        self.assertEqual(out["count"], 1)
        self.assertFalse((target / "项目_资料.md").exists())
        self.assertFalse((target / "子笔记.md").exists())

    def test_folder_node_exports_its_own_text_only(self):
        svc = self._service()
        out = svc.export_nodes([1], str(self.root / "out"))
        target = Path(out["path"])
        self.assertEqual((target / "项目_资料.md").read_text(encoding="utf-8"), "# 根正文\n")
        self.assertFalse((target / "笔记_ A.md").exists())

    def test_multi_nodes_share_one_directory(self):
        svc = self._service()
        out = svc.export_nodes([2, 5], str(self.root / "out"))
        target = Path(out["path"])
        self.assertEqual((target / "笔记_ A.md").read_text(encoding="utf-8"), "正文 A")
        self.assertEqual((target / "子笔记.md").read_text(encoding="utf-8"), "子正文")
        self.assertEqual(out["count"], 2)

    def test_empty_node_is_skipped_with_reason(self):
        svc = self._service()
        out = svc.export_nodes([4, 2], str(self.root / "out"))
        self.assertEqual(out["count"], 1)
        self.assertEqual(len(out["skipped"]), 1)
        self.assertEqual(out["skipped"][0]["name"], "空笔记")

    def test_locked_encrypted_is_skipped(self):
        texts = {1: ("cipher", True), 2: ("正文 A", False)}
        svc = self._service(texts=texts, encryption=_Encryption(unlocked=False))
        out = svc.export_nodes([1, 2], str(self.root / "out"))
        self.assertEqual(out["count"], 1)
        self.assertIn("加密", out["skipped"][0]["reason"])
        self.assertFalse((Path(out["path"]) / "项目_资料.md").exists())

    def test_unlocked_encrypted_is_decrypted(self):
        texts = {1: ("cipher", True), 2: ("正文 A", False)}
        svc = self._service(texts=texts, encryption=_Encryption())
        out = svc.export_nodes([1], str(self.root / "out"))
        self.assertEqual((Path(out["path"]) / "项目_资料.md").read_text(encoding="utf-8"),
                         "解密:cipher")

    def test_attachment_is_copied_as_is(self):
        pdf = self.attach_root / "说明.pdf"
        pdf.write_bytes(b"pdf")
        svc = self._service(entries=[{"id": "att_pdf", "node_id": 2 }],
                            paths={"att_pdf": pdf})
        out = svc.export_attachments(["att_pdf"], str(self.root / "out"))
        target = Path(out["path"])
        self.assertEqual((target / "说明.pdf").read_bytes(), b"pdf")
        self.assertEqual(out["count"], 1)

    def test_same_named_attachments_get_suffix(self):
        first = self.attach_root / "a" / "图片.png"
        second = self.attach_root / "b" / "图片.png"
        first.parent.mkdir()
        second.parent.mkdir()
        first.write_bytes(b"1")
        second.write_bytes(b"2")
        svc = self._service(entries=[{"id": "att_1"}, {"id": "att_2"}],
                            paths={"att_1": first, "att_2": second})
        out = svc.export_attachments(["att_1", "att_2"], str(self.root / "out"))
        target = Path(out["path"])
        self.assertEqual((target / "图片.png").read_bytes(), b"1")
        self.assertEqual((target / "图片 (2).png").read_bytes(), b"2")

    def test_missing_attachment_is_reported(self):
        svc = self._service(entries=[{"id": "att_missing"}], paths={})
        out = svc.export_attachments(["att_missing"], str(self.root / "out"))
        self.assertEqual(out["count"], 0)
        self.assertEqual(out["skipped"][0]["reason"], "附件不可用（missing）")


class ExportApiTest(unittest.TestCase):
    def test_node_and_attachment_endpoints(self):
        class FakeService:
            default_dir = Path(tempfile.gettempdir())

            def __init__(self):
                self.calls = []

            def export_nodes(self, ids, dest):
                self.calls.append(("nodes", ids, dest))
                return {"count": len(ids)}

            def export_attachments(self, ids, dest):
                self.calls.append(("attachments", ids, dest))
                return {"count": len(ids)}

        service = FakeService()
        api = ExportApi(service, lambda title, initial: str(Path(tempfile.gettempdir())))
        dest = str(Path(tempfile.gettempdir()) / "out")
        res = api.export_nodes({"ids": [1, 2], "dest": dest})
        self.assertEqual(res["data"]["count"], 2)
        self.assertEqual(service.calls[0], ("nodes", [1, 2], dest))
        res = api.export_attachments({"ids": ["att_1"], "dest": dest})
        self.assertEqual(res["data"]["count"], 1)
        self.assertEqual(service.calls[1], ("attachments", ["att_1"], dest))

    def test_pick_dir_uses_picker(self):
        picked = str(Path(tempfile.gettempdir()))

        class FakeService:
            default_dir = Path(tempfile.gettempdir())

        api = ExportApi(FakeService(), lambda title, initial: picked)
        self.assertEqual(api.export_pick_dir({})["data"]["path"], picked)
