"""快捷记录：纯渲染、模板存储、服务编排与 API 信封。全部用临时库。"""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from app.api.handlers.quicknote import QuickNoteApi
from app.core.quicknote import derive_title, render_template, tidy
from app.data.json_store import atomic_write
from app.data.quicknote_store import QuickNoteStore
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.errors import AppError
from app.services.node_service import NodeService
from app.services.quicknote_service import QuickNoteService

NOW = datetime(2026, 11, 2, 9, 5, 7)


class TestRender(unittest.TestCase):
    def test_date_tokens(self):
        body = ("{date}|{date:year}|{date:month}|{date:day}|{date:weekday}|"
                "{date:hour}|{date:minute}|{date:second}|{date:month_name}")
        out = render_template(body, NOW)
        self.assertEqual(
            out["skeleton"],
            "2026-11-02|2026|11|02|星期一|09|05|07|十一月")

    def test_unknown_braces_preserved(self):
        out = render_template("a {foo} b {date:nope}", NOW)
        self.assertEqual(out["skeleton"], "a {foo} b {date:nope}")

    def test_title_kept_and_caret_position(self):
        out = render_template("# {title}\n\n{content}\n\n---", NOW)
        self.assertEqual(out["title_index"], 2)
        self.assertEqual(out["skeleton"][out["caret"]:].startswith("\n"), True)
        self.assertIn("{title}", out["skeleton"])

    def test_caret_only_first_placeholder(self):
        out = render_template("前{content}中{cursor}后", NOW)
        self.assertEqual(out["skeleton"], "前中后")
        self.assertEqual(out["caret"], 1)

    def test_no_placeholder_caret_at_end(self):
        out = render_template("只有正文", NOW)
        self.assertEqual(out["caret"], len("只有正文"))

    def test_derive_title(self):
        self.assertEqual(derive_title("# 标题\n正文", 20), "标题")
        self.assertEqual(derive_title("- 列表项", 20), "列表项")
        self.assertEqual(derive_title("**粗体**", 20), "粗体")
        self.assertEqual(derive_title("---\n正文", 20), "正文")
        self.assertEqual(derive_title("{title}\n正文", 20), "正文")
        self.assertEqual(derive_title("", 20), "")
        self.assertEqual(derive_title("一二三四五", 3), "一二三…")

    def test_tidy(self):
        self.assertEqual(tidy("\n\n# 标题   \n\n\n\n正文\n\n"), "# 标题\n\n正文")


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "quick_note.json"
        self.store = QuickNoteStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file_returns_defaults(self):
        data = self.store.read()
        self.assertEqual(len(data["templates"]), 4)
        self.assertEqual(data["templates"][0]["id"], "blank")

    def test_corrupt_file_returns_defaults(self):
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(len(self.store.read()["templates"]), 4)

    def test_empty_template_list_is_kept(self):
        atomic_write(self.path, {"version": 1, "templates": []})
        self.assertEqual(self.store.read()["templates"], [])

    def test_all_dirty_entries_fall_back(self):
        atomic_write(self.path, {"version": 1, "templates": [{"id": "", "name": ""}]})
        self.assertEqual(len(self.store.read()["templates"]), 4)

    def test_clean_and_dedupe(self):
        rows = [
            {"id": "a", "name": "甲", "body": 3, "target_node_id": True},
            {"id": "a", "name": "重复", "body": "x"},
            {"id": "", "name": "无 id"},
            "不是对象",
        ]
        atomic_write(self.path, {"version": 1, "templates": rows})
        items = self.store.read()["templates"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["body"], "")
        self.assertIsNone(items[0]["target_node_id"])

    def test_write_keeps_unknown_top_keys(self):
        atomic_write(self.path, {"version": 1, "templates": [], "custom": {"x": 1}})
        self.store.write([{"id": "a", "name": "甲", "body": "", "target_node_id": None}])
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(raw["custom"], {"x": 1})
        self.assertEqual(raw["templates"][0]["id"], "a")


class ServiceCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        garden = root / "garden.json"
        contents = root / "node_contents.json"
        atomic_write(garden, {"nodes": [], "trash": []})
        atomic_write(contents, {})
        self.store = GardenStore(garden, contents)
        self.store.load()
        self.nodes = NodeService(NodeRepo(self.store), ContentRepo(self.store))
        self.inbox = self.nodes.create_node("草稿箱", None, "folder")
        self.diary = self.nodes.create_node("日记归档", None, "folder")
        self.note = self.nodes.create_node("普通笔记", None, "note")
        self.quick = QuickNoteService(
            self.nodes, QuickNoteStore(root / "quick_note.json"), self.inbox["id"])

    def tearDown(self):
        self.tmp.cleanup()

    def test_snapshot_resolves_defaults_to_inbox(self):
        data = self.quick.snapshot()
        for tpl in data["templates"]:
            self.assertEqual(tpl["resolved_target_id"], self.inbox["id"])
            self.assertTrue(tpl["target_ok"])
        self.assertEqual(data["inbox"]["name"], "草稿箱")
        self.assertEqual([d["name"] for d in data["destinations"]], ["草稿箱", "日记归档"])

    def test_submit_blank_template(self):
        out = self.quick.submit("blank", "随手一记", "正文", None)
        node = self.nodes.nodes.get(out["id"])
        self.assertEqual(node.name, "随手一记")
        self.assertEqual(node.parent_id, self.inbox["id"])
        self.assertEqual(self.nodes.contents.get(out["id"]), "正文")
        self.assertEqual(out["destination"], "草稿箱")
        self.assertFalse(out["fallback"])

    def test_submit_empty_title_with_title_token(self):
        out = self.quick.submit("default", "", "# {title}\n\n正文", None)
        self.assertEqual(out["name"], "未命名记录")
        text = self.nodes.contents.get(out["id"])
        self.assertIn("# 未命名记录", text)
        self.assertNotIn("{title}", text)

    def test_submit_derives_title_from_body(self):
        out = self.quick.submit("blank", "", "## 今天做了什么\n内容", None)
        self.assertEqual(out["name"], "今天做了什么")

    def test_submit_explicit_destination(self):
        out = self.quick.submit("blank", "标题", "正文", self.diary["id"])
        self.assertEqual(out["parent_id"], self.diary["id"])
        self.assertEqual(out["destination"], "日记归档")
        self.assertFalse(out["fallback"])

    def test_invalid_destination_falls_back(self):
        out = self.quick.submit("blank", "标题", "正文", self.note["id"])
        self.assertEqual(out["parent_id"], self.inbox["id"])
        self.assertTrue(out["fallback"])

    def test_template_target_used_when_parent_missing(self):
        self.quick.save_template({
            "id": "diary", "name": "日记", "body": "{content}",
            "target_node_id": self.diary["id"],
        })
        out = self.quick.submit("diary", "标题", "正文", None)
        self.assertEqual(out["parent_id"], self.diary["id"])

    def test_empty_submit_rejected(self):
        with self.assertRaises(AppError) as ctx:
            self.quick.submit("blank", "  ", " \n ", None)
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_save_template_generates_id(self):
        data = self.quick.save_template({"name": "  新模板  ", "body": "x"})
        self.assertEqual(len(data["templates"]), 5)
        added = data["templates"][-1]
        self.assertTrue(added["id"].startswith("tpl-"))
        self.assertEqual(added["name"], "新模板")

    def test_save_template_rejects_bad_target(self):
        with self.assertRaises(AppError) as ctx:
            self.quick.save_template({
                "name": "坏目标", "body": "", "target_node_id": self.note["id"]})
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_set_target_persists(self):
        data = self.quick.set_target("diary", self.diary["id"])
        tpl = next(t for t in data["templates"] if t["id"] == "diary")
        self.assertEqual(tpl["target_node_id"], self.diary["id"])
        self.assertEqual(tpl["resolved_target_id"], self.diary["id"])
        stored = next(t for t in self.quick.store.read()["templates"] if t["id"] == "diary")
        self.assertEqual(stored["target_node_id"], self.diary["id"])

    def test_set_target_none_falls_back_to_inbox(self):
        self.quick.set_target("diary", self.diary["id"])
        data = self.quick.set_target("diary", None)
        tpl = next(t for t in data["templates"] if t["id"] == "diary")
        self.assertIsNone(tpl["target_node_id"])
        self.assertEqual(tpl["resolved_target_id"], self.inbox["id"])

    def test_set_target_missing_template(self):
        with self.assertRaises(AppError) as ctx:
            self.quick.set_target("nope", self.diary["id"])
        self.assertEqual(ctx.exception.code, "NOT_FOUND")

    def test_set_target_rejects_note(self):
        with self.assertRaises(AppError) as ctx:
            self.quick.set_target("diary", self.note["id"])
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_delete_template_requires_one_left(self):
        data = self.quick.snapshot()
        for tpl in data["templates"][:-1]:
            self.quick.delete_template(tpl["id"])
        with self.assertRaises(AppError) as ctx:
            self.quick.delete_template(self.quick.snapshot()["templates"][0]["id"])
        self.assertEqual(ctx.exception.code, "INVALID_ARG")

    def test_delete_missing_template(self):
        with self.assertRaises(AppError) as ctx:
            self.quick.delete_template("nope")
        self.assertEqual(ctx.exception.code, "NOT_FOUND")


class ApiCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        atomic_write(root / "garden.json", {"nodes": [], "trash": []})
        atomic_write(root / "node_contents.json", {})
        store = GardenStore(root / "garden.json", root / "node_contents.json")
        store.load()
        nodes = NodeService(NodeRepo(store), ContentRepo(store))
        inbox = nodes.create_node("草稿箱", None, "folder")
        self.api = QuickNoteApi(QuickNoteService(
            nodes, QuickNoteStore(root / "quick_note.json"), inbox["id"]))

    def test_open_envelope(self):
        res = self.api.open()
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["data"]["templates"]), 4)

    def test_submit_error_envelope(self):
        res = self.api.submit({"template_id": "blank", "title": "", "body": ""})
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["code"], "INVALID_ARG")

    def test_template_set_target_envelope(self):
        res = self.api.template_set_target({"id": "diary", "target_node_id": None})
        self.assertTrue(res["ok"])
        res = self.api.template_set_target({"id": "", "target_node_id": None})
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["code"], "INVALID_ARG")

    def test_long_title_rejected(self):
        """1 万字标题以前会被安静收下，树列表、JSON 与备份跟着胀（体检 P2-25）。"""
        res = self.api.submit({"template_id": "blank", "title": "长" * 201, "body": "正文"})
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["code"], "INVALID_ARG")
        self.assertIn("200", res["error"]["message"])

    def test_long_body_rejected(self):
        res = self.api.submit({"template_id": "blank", "title": "标题",
                               "body": "字" * 200_001})
        self.assertFalse(res["ok"])
        self.assertEqual(res["error"]["code"], "INVALID_ARG")

    def test_normal_length_still_accepted(self):
        # 上限要比正常使用宽得多：200 字标题 + 5 万字正文照收
        res = self.api.submit({"template_id": "blank", "title": "标" * 200,
                               "body": "文" * 50_000})
        self.assertTrue(res["ok"])


if __name__ == "__main__":
    unittest.main()
