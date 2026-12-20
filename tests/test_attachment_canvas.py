"""白板 .canvas 附件的读 / 写回 / 新建：走真实 service，不 stub 落盘。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.data.json_store import atomic_write
from app.errors import AppError, invalid_arg
from app.services.attachment_maintenance import AttachmentMaintenance
from app.services.attachment_ops import AttachmentOps
from app.services.attachment_service import AttachmentService
from app.data.repository import GardenStore


class BaseCanvas(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.att_root = root / "attachments"
        self.att_root.mkdir()
        self.index = root / "attachments.index.json"
        atomic_write(root / "garden.json", {"nodes": [], "attachments": []})
        atomic_write(root / "node_contents.json", {})
        self.store = GardenStore(root / "garden.json", root / "node_contents.json")
        self.store.load()
        self.svc = AttachmentService(self.store, self.att_root, self.index, {".trash"})
        self.maint = AttachmentMaintenance(self.svc)
        self.ops = AttachmentOps(self.store, self.svc, self.maint,
                                 {"deny_suffixes": ["exe"], "dup": "({n})"})
        self.store.raw["nodes"].append({"id": 1, "name": "甲", "parent_id": None,
                                        "type": "note", "order": 1, "attachment_ids": []})
        self.store.invalidate()

    def tearDown(self):
        self.tmp.cleanup()

    def add_canvas(self, eid="att_board", rel="甲/白板.canvas", content='{"nodes":[],"edges":[]}'):
        path = self.att_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        self.store.raw["attachments"].append({
            "id": eid, "relative_path": rel, "original_name": path.name,
            "node_id": 1, "source_node_id": None, "backups": [],
        })
        self.maint.rebuild()
        return path


class TestCanvasRead(BaseCanvas):
    def test_read_returns_original_text(self):
        text = '{"nodes":[{"id":"n1","type":"text","x":1,"y":2,"width":100,"height":50,"text":"hi"}],"edges":[]}'
        self.add_canvas(content=text)
        result = self.ops.canvas_read("att_board")
        self.assertEqual(result["content"], text)
        self.assertEqual(result["name"], "白板.canvas")

    def test_read_returns_owner_node_id(self):
        """标题栏要认「附件归属节点」，所以读接口必须把它带回来。"""
        self.add_canvas()
        self.assertEqual(self.ops.canvas_read("att_board")["node_id"], 1)

    def test_read_missing_file_raises(self):
        self.add_canvas()
        (self.att_root / "甲/白板.canvas").unlink()
        with self.assertRaises(AppError):
            self.ops.canvas_read("att_board")

    def test_read_unknown_id_raises(self):
        with self.assertRaises(AppError):
            self.ops.canvas_read("att_nope")

    def test_read_refuses_non_canvas(self):
        path = self.att_root / "甲/照片.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        self.store.raw["attachments"].append({"id": "att_img", "relative_path": "甲/照片.png",
            "original_name": "照片.png", "node_id": 1})
        self.maint.rebuild()
        with self.assertRaises(AppError):
            self.ops.canvas_read("att_img")


class TestCanvasWrite(BaseCanvas):
    def test_write_keeps_text_and_rebuilds_index(self):
        path = self.add_canvas()
        text = json.dumps({"nodes": [{"id": "n1", "type": "file", "x": 0, "y": 0,
            "width": 240, "height": 100, "file": "甲/笔记.md"}], "edges": []}, ensure_ascii=False)
        result = self.ops.canvas_write("att_board", text)
        self.assertTrue(result["changed"])
        self.assertEqual(path.read_text(encoding="utf-8"), text)   # 原样写回，不重排格式
        self.assertIn("att_board", self.svc.index_data()["entries"])

    def test_write_refuses_invalid_json_and_shape(self):
        self.add_canvas()
        with self.assertRaises(AppError):
            self.ops.canvas_write("att_board", "not json")
        with self.assertRaises(AppError):
            self.ops.canvas_write("att_board", '{"nodes":"oops"}')

    def test_write_refuses_oversize(self):
        self.add_canvas()
        with self.assertRaises(AppError):
            self.ops.canvas_write("att_board", "x" * (4 * 1024 * 1024 + 1))

    def test_write_does_not_pile_snapshots(self):
        self.add_canvas()
        for i in range(5):
            self.ops.canvas_write("att_board", json.dumps({"nodes": [], "edges": [], "n": i}))
        baks = list((self.att_root / "甲").glob("*.bak*"))
        self.assertEqual(baks, [], "白板保存不该堆 .bak 快照")

    def test_write_refuses_non_canvas(self):
        path = self.att_root / "甲/照片.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        self.store.raw["attachments"].append({"id": "att_img", "relative_path": "甲/照片.png",
            "original_name": "照片.png", "node_id": 1})
        self.maint.rebuild()
        with self.assertRaises(AppError):
            self.ops.canvas_write("att_img", '{"nodes":[],"edges":[]}')

    def test_write_refuses_blank_content(self):
        self.add_canvas()
        for bad in ("", "   ", None):
            with self.assertRaises(AppError):
                self.ops.canvas_write("att_board", bad)
        # 坏内容一律不落盘：原文件还在
        self.assertEqual((self.att_root / "甲/白板.canvas").read_text(encoding="utf-8"),
                         '{"nodes":[],"edges":[]}')

    def test_write_accepts_exactly_4mb(self):
        """上限是「大于 4MB 才拒」：正好 4MB 必须能存，否则用户会在临界值上莫名失败。"""
        self.add_canvas()
        head = '{"nodes":[],"edges":[],"pad":"'
        tail = '"}'
        size = 4 * 1024 * 1024
        text = head + "x" * (size - len(head.encode()) - len(tail.encode())) + tail
        self.assertEqual(len(text.encode("utf-8")), size)
        self.assertTrue(self.ops.canvas_write("att_board", text)["changed"])
        self.assertEqual((self.att_root / "甲/白板.canvas").stat().st_size, size)
        with self.assertRaises(AppError):
            self.ops.canvas_write("att_board", text + " ")

    def test_write_unicode_roundtrip(self):
        """中文 / emoji 必须原样落盘：写坏了 Obsidian 打开就是一堆问号。"""
        self.add_canvas()
        text = json.dumps({"nodes": [{"id": "n1", "type": "text", "x": 0, "y": 0,
            "width": 200, "height": 80, "text": "夏蝉 · 思维链接 🌿\n第二行"}],
            "edges": []}, ensure_ascii=False, indent=2)
        self.ops.canvas_write("att_board", text)
        self.assertEqual(self.ops.canvas_read("att_board")["content"], text)

    def test_write_keeps_index_single_entry(self):
        """连写多次不能把索引写重复／写丢：entries 里始终只有这一条。"""
        self.add_canvas()
        for i in range(3):
            self.ops.canvas_write("att_board", json.dumps({"nodes": [], "edges": [], "i": i}))
        entries = self.svc.index_data()["entries"]
        self.assertIn("att_board", entries)
        self.assertEqual(entries["att_board"]["rel"], "甲/白板.canvas")
        atts = [a for a in self.store.raw["attachments"] if a.get("id") == "att_board"]
        self.assertEqual(len(atts), 1)


class TestCanvasCreate(BaseCanvas):
    def test_create_blank_canvas_attached_to_node(self):
        result = self.ops.canvas_create(1, "新白板")
        path = self.att_root / result["rel"]
        self.assertTrue(path.is_file())
        self.assertEqual(path.suffix, ".canvas")
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"nodes": [], "edges": []})
        entry = next(e for e in self.store.raw["attachments"] if e["id"] == result["id"])
        self.assertEqual(entry["node_id"], 1)
        self.assertIn(result["id"], self.svc.index_data()["entries"])

    def test_create_duplicate_name_gets_suffix(self):
        first = self.ops.canvas_create(1, "白板")
        second = self.ops.canvas_create(1, "白板")
        self.assertNotEqual(first["name"], second["name"])
        self.assertTrue(second["name"].startswith("白板"))

    def test_create_name_with_extension_not_doubled(self):
        """用户把名字写成「方案.canvas」时，不许变成「方案.canvas.canvas」。"""
        result = self.ops.canvas_create(1, "方案.canvas")
        self.assertEqual(result["name"], "方案.canvas")

    def test_create_name_cannot_escape_node_folder(self):
        """名字里带 ../ 或分隔符时，文件必须还落在该节点目录里。"""
        for bad in ("../逃逸", "a/b", "..\\逃逸", "  "):
            result = self.ops.canvas_create(1, bad)
            rel = result["rel"]
            self.assertFalse(rel.startswith("..") or "/../" in rel, rel)
            self.assertTrue((self.att_root / rel).is_file(), rel)
            self.assertEqual((self.att_root / rel).parent.name, "甲")

    def test_create_unknown_node_raises(self):
        with self.assertRaises(AppError):
            self.ops.canvas_create(999, "白板")

    def test_create_blank_then_write_then_read(self):
        """新建 → 画内容 → 读回：三步走通才算白板链路完整。"""
        created = self.ops.canvas_create(1, "链路")
        self.assertEqual(json.loads(self.ops.canvas_read(created["id"])["content"]),
                         {"nodes": [], "edges": []})
        text = json.dumps({"nodes": [{"id": "n1", "type": "text", "x": 10, "y": 20,
            "width": 240, "height": 100, "text": "第一张卡"}], "edges": []}, ensure_ascii=False)
        self.ops.canvas_write(created["id"], text)
        self.assertEqual(self.ops.canvas_read(created["id"])["content"], text)


class TestCanvasRefs(BaseCanvas):
    """白板文件层级的两栏引用：与列表节点同名字段，存进附件记录 / garden.json。"""

    def setUp(self):
        super().setUp()
        self.store.raw["nodes"].append({"id": 2, "name": "笔记", "parent_id": 1,
                                        "type": "note", "order": 2, "attachment_ids": []})
        (self.att_root / "甲").mkdir(parents=True, exist_ok=True)
        (self.att_root / "甲/照片.png").write_bytes(b"x")
        self.store.raw["attachments"].append({
            "id": "att_img", "relative_path": "甲/照片.png", "original_name": "照片.png",
            "node_id": 1, "source_node_id": None,
        })
        self.store.invalidate()
        self.maint.rebuild()
        self.add_canvas()

    def _canvas(self, *files):
        return json.dumps({"nodes": [{"id": f"n{i}", "type": "file", "x": 0, "y": 0,
            "width": 240, "height": 100, "file": ref} for i, ref in enumerate(files)],
            "edges": []}, ensure_ascii=False)

    def test_read_returns_ref_fields_from_entry(self):
        self.store.raw["attachments"][-1]["referenced_node_ids"] = [2]
        self.store.raw["attachments"][-1]["attachment_ids"] = ["att_img"]
        result = self.ops.canvas_read("att_board")
        self.assertEqual(result["referenced_node_ids"], [2])
        self.assertEqual(result["attachment_ids"], ["att_img"])

    def test_read_tolerates_wrong_ref_field_types(self):
        """两栏被手改成数字/字符串（改库改坏了）：白板照样打开，脏值当空。"""
        entry = self.store.raw["attachments"][-1]
        entry["referenced_node_ids"] = 2            # 不是列表
        entry["attachment_ids"] = "att_img"         # 字符串（list() 会拆成字符）
        result = self.ops.canvas_read("att_board")
        self.assertEqual(result["referenced_node_ids"], [])
        self.assertEqual(result["attachment_ids"], [])
        self.assertIn("nodes", result["content"])

    def test_read_filters_bad_ids_in_list(self):
        """列表里混了 None / bool / 浮点 / 空串 / 错类型 id：只留对得上的。"""
        entry = self.store.raw["attachments"][-1]
        entry["referenced_node_ids"] = [2, None, True, "", 3.5, 4]
        entry["attachment_ids"] = ["att_img", "", 7, None, "att_pdf"]
        result = self.ops.canvas_read("att_board")
        self.assertEqual(result["referenced_node_ids"], [2, 4])
        self.assertEqual(result["attachment_ids"], ["att_img", "att_pdf"])

    def test_write_projects_refs_into_garden_json(self):
        result = self.ops.canvas_write("att_board", self._canvas("甲/笔记.md", "甲/照片.png"))
        self.assertEqual(result["referenced_node_ids"], [2])
        self.assertEqual(result["attachment_ids"], ["att_img"])
        entry = next(e for e in self.store.raw["attachments"] if e["id"] == "att_board")
        self.assertEqual(entry["referenced_node_ids"], [2])
        self.assertEqual(entry["attachment_ids"], ["att_img"])
        saved = json.loads(self.store.garden_path.read_text(encoding="utf-8"))
        saved_entry = next(e for e in saved["attachments"] if e["id"] == "att_board")
        self.assertEqual(saved_entry["referenced_node_ids"], [2])
        self.assertEqual(saved_entry["attachment_ids"], ["att_img"])

    def test_write_drops_stale_refs_and_ignores_self(self):
        self.ops.canvas_write("att_board", self._canvas("甲/笔记.md", "甲/白板.canvas"))
        entry = next(e for e in self.store.raw["attachments"] if e["id"] == "att_board")
        self.assertEqual(entry["referenced_node_ids"], [2])
        self.assertEqual(entry["attachment_ids"], [])
        self.ops.canvas_write("att_board", self._canvas())
        self.assertEqual(entry["referenced_node_ids"], [])
        self.assertEqual(entry["attachment_ids"], [])

    def test_write_without_refs_leaves_empty_lists(self):
        result = self.ops.canvas_write("att_board", self._canvas())
        self.assertEqual(result["referenced_node_ids"], [])
        self.assertEqual(result["attachment_ids"], [])

    def test_write_matches_unique_name_when_path_is_stale(self):
        """路径对不上（笔记挪过/卡没更新）时，同名唯一仍认——歧义才漏。"""
        result = self.ops.canvas_write("att_board", self._canvas("旧目录/笔记.md"))
        self.assertEqual(result["referenced_node_ids"], [2])

    def test_write_ignores_ambiguous_name(self):
        """同名的有两篇：路径又对不上，宁可不认，不能瞎挂一篇。"""
        self.store.raw["nodes"].append({"id": 3, "name": "笔记", "parent_id": None,
                                        "type": "note", "order": 3, "attachment_ids": []})
        self.store.invalidate()
        result = self.ops.canvas_write("att_board", self._canvas("旧目录/笔记.md"))
        self.assertEqual(result["referenced_node_ids"], [])

    def test_write_matches_raw_name_path_with_illegal_char(self):
        """节点名带冒号时附件目录会被 sanitize（: → _），画布却按原始名写路径。"""
        self.store.raw["nodes"].append({"id": 4, "name": "13:20 复盘", "parent_id": 1,
                                        "type": "note", "order": 4, "attachment_ids": []})
        self.store.invalidate()
        result = self.ops.canvas_write("att_board", self._canvas("甲/13:20 复盘.md"))
        self.assertEqual(result["referenced_node_ids"], [4])


if __name__ == "__main__":
    unittest.main()
