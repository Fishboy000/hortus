"""白板关系口径：引用提示 / 搜索 / 删除清理 / 改名补链。

走真实 store 与真实文件，只有节点内容用内存数据；白板写操作一律在临时目录里。
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core import canvas_paths, canvas_ref
from app.data.json_store import atomic_write
from app.errors import AppError
from app.data.repository import ContentRepo, GardenStore, NodeRepo
from app.events import subscribe, unsubscribe
from app.services.attachment_dir_sync import AttachmentDirSync
from app.services.attachment_maintenance import AttachmentMaintenance
from app.services.attachment_ops import AttachmentOps
from app.services.attachment_refs import AttachmentRefs
from app.services.attachment_service import AttachmentService
from app.services.node_service import NodeService
from app.services.search_service import SearchService


def _canvas(*cards: dict) -> str:
    return json.dumps({"nodes": list(cards), "edges": []}, ensure_ascii=False, indent=2)


def _file_card(node_id: str, ref: str) -> dict:
    return {"id": node_id, "type": "file", "file": ref, "x": 0, "y": 0,
            "width": 200, "height": 100}


class TestCanvasCore(unittest.TestCase):
    def test_text_of_collects_text_label_file_url(self):
        data = canvas_ref.parse(_canvas(
            {"id": "t1", "type": "text", "text": "第一行\n第二行"},
            _file_card("f1", "甲/李四.md"),
            {"id": "l1", "type": "link", "url": "https://example.com"},
        ))
        text = canvas_ref.text_of(data)
        self.assertIn("第一行", text)
        self.assertIn("甲/李四.md", text)
        self.assertIn("https://example.com", text)

    def test_text_of_bad_canvas_is_empty(self):
        self.assertEqual(canvas_ref.text_of(canvas_ref.parse("not json")), "")
        self.assertEqual(canvas_ref.text_of(canvas_ref.parse('{"edges":[]}')), "")

    def test_ref_sources_marks_whiteboard(self):
        class _Node:
            def __init__(self, nid, name, ids=()):
                self.id, self.name, self.attachment_ids = nid, name, list(ids)
        nodes = [_Node(1, "甲"), _Node(2, "乙方", ["att_img"])]
        entries = [{"id": "att_img", "node_id": 2, "relative_path": "甲/乙方/图.png"},
                   {"id": "att_board", "node_id": 1, "relative_path": "甲/白板.canvas",
                    "attachment_ids": ["att_img"]}]
        rows = canvas_ref.ref_sources(nodes, entries, {"att_img"})
        self.assertEqual([(r["via"], r["att_id"]) for r in rows],
                         [("whiteboard", "att_board")])
        self.assertEqual(rows[0]["node_name"], "甲")

    def test_ref_sources_skips_owner_and_self(self):
        class _Node:
            def __init__(self, nid, name, ids=()):
                self.id, self.name, self.attachment_ids = nid, name, list(ids)
        nodes = [_Node(1, "甲"), _Node(2, "乙方", ["att_img"])]
        entries = [{"id": "att_img", "node_id": 2, "relative_path": "甲/乙方/图.png"},
                   {"id": "att_board", "node_id": 1, "relative_path": "甲/白板.canvas",
                    "attachment_ids": ["att_img"]}]
        # 主归属节点本身不算引用方：只剩白板那一条
        rows = canvas_ref.ref_sources(nodes, entries, {"att_img"})
        self.assertEqual([(r["via"], r["att_id"]) for r in rows],
                         [("whiteboard", "att_board")])
        # 删的就是这块板：它不能算「被自己引用」
        self.assertEqual(
            canvas_ref.ref_sources(nodes, entries, {"att_img", "att_board"}), [])

    def test_prune_only_touches_canvas_records(self):
        entries = [
            {"id": "att_board", "relative_path": "甲/板.canvas",
             "referenced_node_ids": [2, 3], "attachment_ids": []},
            {"id": "att_img", "relative_path": "甲/图.png",
             "referenced_node_ids": [2], "attachment_ids": []},
            {"id": "att_bad", "relative_path": "甲/坏.canvas",
             "referenced_node_ids": "oops"},
        ]
        self.assertTrue(canvas_ref.prune(entries, {2}))
        self.assertEqual(entries[0]["referenced_node_ids"], [3])
        self.assertEqual(entries[1]["referenced_node_ids"], [2])   # 非白板不动
        self.assertEqual(entries[2]["referenced_node_ids"], "oops")  # 坏形状不动

    def test_prune_no_change_returns_false(self):
        entries = [{"id": "b", "relative_path": "甲/板.canvas", "referenced_node_ids": [2]}]
        self.assertFalse(canvas_ref.prune(entries, {9}))

    def test_rewrite_exact_only(self):
        raw = _canvas(_file_card("f1", "开题报告.md"),
                      _file_card("f2", "旧开题报告.md"))
        text, hits = canvas_paths.rewrite_refs(
            raw, {"开题报告.md": "新开题报告.md"})
        self.assertEqual(hits, 1)
        self.assertIn('"file": "新开题报告.md"', text)
        self.assertIn('"file": "旧开题报告.md"', text)   # 包含关系不误伤

    def test_rewrite_prefix_for_attachments(self):
        raw = _canvas(_file_card("f1", "甲/李四/图.png"),
                      _file_card("f2", "甲/李四/子/深.png"))
        text, hits = canvas_paths.rewrite_refs(raw, {}, {"甲/李四": "甲/王五"})
        self.assertEqual(hits, 2)
        self.assertNotIn("李四/", text)

    def test_rewrite_keeps_original_format(self):
        raw = '{"nodes":[{"type":"file","file":"甲/李四.md","x":0}],"edges":[]}'
        text, hits = canvas_paths.rewrite_refs(raw, {"甲/李四.md": "甲/王五.md"})
        self.assertEqual(hits, 1)
        self.assertNotIn("\n  ", text)          # 没有整份 dump 的缩进变化
        self.assertTrue(text.startswith('{"nodes":[{"type":"file","file":"甲/王五.md"'))

    def test_rewrite_mapping_keys_are_case_insensitive(self):
        """AttachmentOps 传的是原名（可能带大写），查表必须折小写。"""
        raw = _canvas(_file_card("f1", "Photos/图.png"))
        text, hits = canvas_paths.rewrite_refs(
            raw, {"Photos/图.png": "Photos/新图.png"})
        self.assertEqual(hits, 1)
        self.assertIn('"file": "Photos/新图.png"', text)


class BaseWork(unittest.TestCase):
    """两个节点（甲 / 甲·李四）、一条图片附件、一块挂在甲下的白板。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.att_root = self.root / "attachments"
        self.att_root.mkdir()
        self._make_store()
        self._wire_services()
        self._seed_disk()
        self._seed_attachments()

    def tearDown(self):
        self.tmp.cleanup()

    def _make_store(self) -> None:
        atomic_write(self.root / "garden.json", {
            "nodes": [
                {"id": 1, "name": "甲", "parent_id": None, "type": "note",
                 "order": 1, "attachment_ids": [], "referenced_node_ids": []},
                {"id": 2, "name": "李四", "parent_id": 1, "type": "note",
                 "order": 1, "attachment_ids": [], "referenced_node_ids": []},
            ],
            "attachments": [],
        })
        atomic_write(self.root / "node_contents.json", {})
        self.store = GardenStore(self.root / "garden.json",
                                 self.root / "node_contents.json")
        self.store.load()

    def _wire_services(self) -> None:
        self.svc = AttachmentService(self.store, self.att_root,
                                     self.root / "attachments.index.json", {".trash"})
        self.maint = AttachmentMaintenance(self.svc)
        self.ops = AttachmentOps(self.store, self.svc, self.maint,
                                 {"deny_suffixes": ["exe"], "dup": "({n})"})
        self.refs = AttachmentRefs(self.store, self.svc)
        self.sync = AttachmentDirSync(self.store, self.att_root, {"dup": "({n})"},
                                      self.svc.refresh)
        self.nodes = NodeService(NodeRepo(self.store), ContentRepo(self.store), self.sync)

    def _seed_disk(self) -> None:
        self._make_file("甲/李四/图.png", b"png")
        self._make_canvas("甲/白板.canvas", _canvas(
            {"id": "t1", "type": "text", "text": "白板里写着雪线高度"},
            _file_card("f1", "甲/李四.md"),
            _file_card("f2", "甲/李四/图.png"),
        ))

    def _seed_attachments(self) -> None:
        self.store.raw["attachments"] += [
            {"id": "att_img", "relative_path": "甲/李四/图.png",
             "original_name": "图.png", "node_id": 2, "backups": [],
             "attachment_ids": [], "referenced_node_ids": []},
            {"id": "att_board", "relative_path": "甲/白板.canvas",
             "original_name": "白板.canvas", "node_id": 1, "backups": [],
             "attachment_ids": ["att_img"], "referenced_node_ids": [2]},
        ]
        self.store.invalidate()
        self.maint.rebuild()

    def tearDown(self):
        self.tmp.cleanup()

    def _make_file(self, rel: str, data: bytes) -> Path:
        path = self.att_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def _make_canvas(self, rel: str, text: str) -> Path:
        path = self.att_root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path


class TestReferences(BaseWork):
    def test_locations_include_whiteboard(self):
        rows = self.refs.locations_of("att_img")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["via"], "whiteboard")
        self.assertEqual(rows[0]["att_id"], "att_board")
        self.assertEqual(rows[0]["node_id"], 1)
        # 提示里叫「白板」而不带 .canvas 后缀（后缀是给系统看的）
        self.assertEqual(rows[0]["att_name"], "白板")
        self.assertEqual(canvas_ref.plain_name("图.png"), "图.png")

    def test_delete_collects_whiteboard_refs(self):
        """删除原件前会先收集引用方，白板那一路不能漏（否则删完板里剩破卡）。"""
        found = self.ops._reference_locations({"att_img"})
        self.assertEqual([r["att_id"] for r in found], ["att_board"])


class TestSearch(BaseWork):
    def _search(self, keyword: str):
        svc = SearchService(NodeRepo(self.store), ContentRepo(self.store), self.svc)
        return svc.query(keyword)

    def test_whiteboard_text_hits_owner_node(self):
        hits = self._search("雪线高度")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["id"], 1)
        self.assertEqual(hits[0]["matched_in"], "whiteboard")
        self.assertEqual(hits[0]["board_name"], "白板")       # 板名去掉 .canvas
        self.assertEqual(hits[0]["att_id"], "att_board")
        self.assertIn("雪线", hits[0]["snippet"])

    def test_board_name_hits_like_a_name(self):
        """搜板名也要能搜到这块板，而且排在「正文里恰好有这几个字」前面。"""
        hits = self._search("白板")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["matched_in"], "whiteboard")
        self.assertEqual(hits[0]["board_name"], "白板")
        self.assertEqual(hits[0]["snippet"], "")            # 名字已写在 label 上
        self.assertEqual(hits[0]["score"], 2)

    def test_two_boards_report_their_own_names(self):
        """一篇笔记下两块板，各出各的一条，不能合并成「白板 · 节点名」。"""
        self._make_canvas("甲/流程一.canvas", _canvas(
            {"id": "t9", "type": "text", "text": "净化流程里的第一块"}))
        self.store.raw["attachments"].append({
            "id": "att_board2", "relative_path": "甲/流程一.canvas",
            "original_name": "流程一.canvas", "node_id": 1, "backups": [],
            "attachment_ids": [], "referenced_node_ids": []})
        self.store.invalidate()
        hits = self._search("净化流程")
        names = [h["board_name"] for h in hits if h["matched_in"] == "whiteboard"]
        self.assertEqual(names, ["流程一"])
        self.assertEqual({h["id"] for h in hits}, {1})

    def test_whiteboard_text_case_insensitive(self):
        self._make_canvas("甲/白板.canvas", _canvas(
            {"id": "t1", "type": "text", "text": "Alpine Zone 笔记"}))
        self.svc.refresh()
        hits = self._search("alpine zone")
        self.assertEqual([h["id"] for h in hits], [1])

    def test_node_and_board_name_both_show(self):
        """节点自己就叫「白板」时，节点命中之外还要有「白板「白板」」那一条。"""
        self.nodes.update_node(1, {"name": "白板"})
        hits = self._search("白板")
        node_hits = [h for h in hits if h["matched_in"] in ("name", "content")]
        board_hits = [h for h in hits if h["matched_in"] == "whiteboard"]
        self.assertEqual(len(node_hits), 1)
        self.assertEqual(len(board_hits), 1)
        self.assertEqual(board_hits[0]["board_name"], "白板")
        self.assertEqual(board_hits[0]["score"], 2)

    def test_board_content_not_duplicated_when_node_matches(self):
        """节点正文已命中时，板里同样的字不再刷第二条（只认板名）。"""
        ContentRepo(self.store).save(1, "雪线高度在这里")
        hits = self._search("雪线高度")
        kinds = [h["matched_in"] for h in hits]
        self.assertEqual(kinds, ["content"])

    def test_node_content_still_wins(self):
        """正文命中优先，白板不当第二份正文：同节点只出一条。"""
        self.store.raw.setdefault("contents", {})
        ContentRepo(self.store).save(1, "雪线高度在这里")
        hits = self._search("雪线高度")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["matched_in"], "content")


class TestPrune(BaseWork):
    def test_delete_node_prunes_canvas_record(self):
        self.nodes.delete_node(2)
        entry = next(e for e in self.store.raw["attachments"] if e["id"] == "att_board")
        self.assertEqual(entry["referenced_node_ids"], [])

    def test_delete_ignores_string_record(self):
        entry = next(e for e in self.store.raw["attachments"] if e["id"] == "att_board")
        entry["referenced_node_ids"] = "oops"
        self.nodes.delete_node(2)               # 不崩
        self.assertEqual(entry["referenced_node_ids"], "oops")


class TestRenameRelink(BaseWork):

    def test_root_level_relink_without_dir_move(self):
        """根层节点没有附件目录可搬时只补笔记卡：附件路径没变，不能跟着一起改。"""
        self.sync.sync((), (), {"甲/李四.md": "甲/王五.md"})
        text = (self.att_root / "甲/白板.canvas").read_text(encoding="utf-8")
        self.assertIn("甲/王五.md", text)
        self.assertIn("甲/李四/图.png", text)

    def test_rename_rewrites_note_and_attachment_paths(self):
        self.nodes.update_node(2, {"name": "王五"})
        text = (self.att_root / "甲/白板.canvas").read_text(encoding="utf-8")
        self.assertNotIn("甲/李四.md", text)
        self.assertIn("甲/王五.md", text)
        self.assertIn("甲/王五/图.png", text)
        # 文件真的搬了：旧目录没了、新目录里有图
        self.assertFalse((self.att_root / "甲/李四").exists())
        self.assertTrue((self.att_root / "甲/王五/图.png").is_file())

    def test_rename_without_change_keeps_canvas_bytes(self):
        before = (self.att_root / "甲/白板.canvas").read_bytes()
        self.nodes.update_node(1, {"tags": ["x"]})   # 没改名
        after = (self.att_root / "甲/白板.canvas").read_bytes()
        self.assertEqual(before, after)

    def test_move_rewrites_paths(self):
        self.nodes.move_node(2, None)                # 李四 提到根层
        text = (self.att_root / "甲/白板.canvas").read_text(encoding="utf-8")
        self.assertIn("李四.md", text)
        self.assertNotIn("甲/李四.md", text)

    def test_rename_keeps_unrelated_cards(self):
        self._make_canvas("甲/白板.canvas", _canvas(
            _file_card("f1", "别处/另一篇.md"),
            _file_card("f2", "甲/李四.md"),
        ))
        self.nodes.update_node(2, {"name": "王五"})
        text = (self.att_root / "甲/白板.canvas").read_text(encoding="utf-8")
        self.assertIn("别处/另一篇.md", text)
        self.assertIn("甲/王五.md", text)


class TestRewriteEdges(BaseWork):
    """字节级与内容边界：行尾 / BOM / 特殊字符 / 共享引用 / 裸名不误伤。"""

    def _bytes(self) -> bytes:
        return (self.att_root / "甲/白板.canvas").read_bytes()

    def _text(self) -> str:
        return (self.att_root / "甲/白板.canvas").read_text(encoding="utf-8")

    def test_crlf_is_preserved(self):
        """CRLF 画布补链后仍是 CRLF：除那一处路径外字节不变。"""
        raw = _canvas(_file_card("f1", "甲/李四/图.png")).replace("\n", "\r\n")
        (self.att_root / "甲/白板.canvas").write_bytes(raw.encode("utf-8"))
        self.ops.rename("att_img", "图2.png")
        data = self._bytes()
        self.assertIn("甲/李四/图2.png".encode("utf-8"), data)
        self.assertEqual(data.count(b"\r\n"), data.count(b"\n"))   # 没有裸 LF 混进来

    def test_bom_is_preserved(self):
        text = _canvas(_file_card("f1", "甲/李四/图.png"))
        (self.att_root / "甲/白板.canvas").write_bytes(
            b"\xef\xbb\xbf" + text.encode("utf-8"))
        self.ops.rename("att_img", "图2.png")
        data = self._bytes()
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        self.assertIn("甲/李四/图2.png".encode("utf-8"), data)

    def test_special_chars_in_file_name(self):
        """空格 / # / % 这类在路径里合法、在正则里是特殊字符的名字要照换。"""
        self._make_file("甲/李四/图 1#100%.png", b"png")
        entry = self.store.raw["attachments"][0]
        entry["relative_path"] = "甲/李四/图 1#100%.png"
        entry["original_name"] = "图 1#100%.png"
        self.store.invalidate()
        self.maint.rebuild()
        self._make_canvas("甲/白板.canvas", _canvas(
            _file_card("f1", "甲/李四/图 1#100%.png")))
        self.ops.rename("att_img", "新 名#2%.png")
        self.assertIn("甲/李四/新 名#2%.png", self._text())

    def test_two_boards_both_relinked(self):
        self._make_canvas("甲/第二块.canvas", _canvas(
            _file_card("f9", "甲/李四/图.png")))
        self.store.raw["attachments"].append({
            "id": "att_board2", "relative_path": "甲/第二块.canvas",
            "original_name": "第二块.canvas", "node_id": 1, "backups": [],
            "attachment_ids": [], "referenced_node_ids": []})
        self.store.invalidate()
        self.maint.rebuild()
        self.ops.rename("att_img", "图2.png")
        for rel in ("甲/白板.canvas", "甲/第二块.canvas"):
            text = (self.att_root / rel).read_text(encoding="utf-8")
            self.assertIn("甲/李四/图2.png", text)

    def test_canvas_referencing_another_canvas(self):
        """板里引用另一块板（.canvas 文件本身）：那块板改名，卡也要跟。"""
        self._make_canvas("甲/子板.canvas", _canvas())
        self.store.raw["attachments"].append({
            "id": "att_sub", "relative_path": "甲/子板.canvas",
            "original_name": "子板.canvas", "node_id": 1, "backups": [],
            "attachment_ids": [], "referenced_node_ids": []})
        self.store.invalidate()
        self.maint.rebuild()
        self._make_canvas("甲/白板.canvas", _canvas(
            _file_card("f1", "甲/子板.canvas")))
        self.ops.rename("att_sub", "子板2.canvas")
        self.assertIn("甲/子板2.canvas", self._text())

    def test_bare_name_card_is_left_alone(self):
        """裸名卡（历史数据）不认识：宁可不改，也不猜它指向哪份文件。"""
        self._make_canvas("甲/白板.canvas", _canvas(_file_card("f1", "图.png")))
        self.ops.rename("att_img", "图2.png")
        self.assertIn('"file": "图.png"', self._text())


class TestAttachmentRenameRelink(BaseWork):
    """附件自己改名 / 移动：白板 `file` 卡要跟着换（节点没动，dir_sync 不会跑）。"""

    def _text(self) -> str:
        return (self.att_root / "甲/白板.canvas").read_text(encoding="utf-8")

    def test_attachment_rename_relinks_card(self):
        self.ops.rename("att_img", "图2.png")
        text = self._text()
        self.assertIn("甲/李四/图2.png", text)
        self.assertNotIn('"file": "甲/李四/图.png"', text)
        self.assertTrue((self.att_root / "甲/李四/图2.png").is_file())

    def test_attachment_move_relinks_card(self):
        self.ops.move("att_img", 1)                    # 从李四挪到甲
        self.assertIn("甲/图.png", self._text())
        self.assertTrue((self.att_root / "甲/图.png").is_file())

    def test_relink_keeps_lookalike_cards(self):
        self._make_canvas("甲/白板.canvas", _canvas(
            _file_card("f1", "甲/李四/图.png.old"),
            _file_card("f2", "甲/李四/图.png"),
        ))
        self.ops.rename("att_img", "图2.png")
        text = self._text()
        self.assertIn("甲/李四/图.png.old", text)      # 整条全等，不吃子串
        self.assertIn("甲/李四/图2.png", text)

    def test_case_only_rename_relinks_card(self):
        self.ops.rename("att_img", "图.PNG")
        self.assertIn("甲/李四/图.PNG", self._text())

    def test_rename_event_carries_rel_pair(self):
        """事件必须带 old_rel / rel：开着的白板靠它把内存里的卡一起换掉。"""
        got = []
        handler = got.append
        subscribe("attachments:changed", handler)
        try:
            self.ops.rename("att_img", "图2.png")
        finally:
            unsubscribe("attachments:changed", handler)
        last = got[-1]
        self.assertEqual(last.get("action"), "rename")
        self.assertEqual(last.get("old_rel"), "甲/李四/图.png")
        self.assertEqual(last.get("rel"), "甲/李四/图2.png")

    def test_move_event_carries_rel_pair(self):
        got = []
        handler = got.append
        subscribe("attachments:changed", handler)
        try:
            self.ops.move("att_img", 1)
        finally:
            unsubscribe("attachments:changed", handler)
        last = got[-1]
        self.assertEqual(last.get("old_rel"), "甲/李四/图.png")
        self.assertEqual(last.get("rel"), "甲/图.png")

    def test_fs_rename_after_audit_apply_relinks_card(self):
        """在文件系统里改名（软件外）→ 对账认领后，画布卡也要换成新路径。"""
        (self.att_root / "甲/李四/图.png").rename(self.att_root / "甲/李四/图2.png")
        res = self.maint.apply([{"id": "att_img", "state": "relocated",
                                 "actual": "甲/李四/图2.png"}])
        self.assertEqual(res.get("updated"), 1)
        self.assertEqual(res.get("cards"), 1)
        self.assertIn("甲/李四/图2.png", self._text())
        self.assertNotIn('"file": "甲/李四/图.png"', self._text())

    def test_apply_event_carries_relinks(self):
        """对账认领一次可能改多条，事件用 relinks 数组给全：开着的白板逐对本。"""
        (self.att_root / "甲/李四/图.png").rename(self.att_root / "甲/李四/图2.png")
        got = []
        handler = got.append
        subscribe("attachments:changed", handler)
        try:
            self.maint.apply([{"id": "att_img", "state": "relocated",
                               "actual": "甲/李四/图2.png"}])
        finally:
            unsubscribe("attachments:changed", handler)
        self.assertEqual(got[-1].get("action"), "apply")
        self.assertEqual(got[-1].get("relinks"),
                         [{"old": "甲/李四/图.png", "rel": "甲/李四/图2.png"}])

    def test_repoint_does_not_touch_cards(self):
        """只改引用归属、文件原地不动：卡不该动。"""
        before = self._text()
        self.ops.move("att_img", 1, mode="repoint")
        self.assertEqual(before, self._text())
        self.assertTrue((self.att_root / "甲/李四/图.png").is_file())

    def test_conflict_rename_leaves_cards(self):
        """目标名已被别人占：改名被拒，卡一个字都不许动（不能半改）。"""
        self._make_file("甲/李四/图2.png", b"other")
        with self.assertRaises(AppError):
            self.ops.rename("att_img", "图2.png")
        self.assertIn('"file": "甲/李四/图.png"', self._text())

    def test_same_name_rename_is_noop(self):
        res = self.ops.rename("att_img", "图.png")
        self.assertFalse(res["changed"])
        self.assertIn('"file": "甲/李四/图.png"', self._text())

    def test_archive_and_restore_keeps_cards_resolvable(self):
        """归档再恢复：白板卡仍指向真实存在的文件（不崩、不误伤）。"""
        self.sync.archive(("甲", "李四"), 2)
        self.sync.restore(2)
        ref = "甲/李四/图.png"
        self.assertTrue((self.att_root / ref).is_file())
        self.assertIn(f'"file": "{ref}"', self._text())


class TestRenameSequences(BaseWork):
    """叠加场景：连着改、移动加改名、谁先谁后、白板自己改名。"""

    def _text(self) -> str:
        return (self.att_root / "甲/白板.canvas").read_text(encoding="utf-8")

    def test_double_rename_converges(self):
        got = []
        handler = got.append
        subscribe("attachments:changed", handler)
        try:
            self.ops.rename("att_img", "图2.png")
            self.ops.rename("att_img", "图3.png")
        finally:
            unsubscribe("attachments:changed", handler)
        text = self._text()
        self.assertIn("甲/李四/图3.png", text)
        self.assertNotIn("图2.png", text)
        self.assertEqual([(g.get("old_rel"), g.get("rel")) for g in got
                          if g.get("old_rel")],
                         [("甲/李四/图.png", "甲/李四/图2.png"),
                          ("甲/李四/图2.png", "甲/李四/图3.png")])

    def test_move_then_rename(self):
        self.ops.move("att_img", 1)
        self.ops.rename("att_img", "图2.png")
        text = self._text()
        self.assertIn("甲/图2.png", text)
        self.assertTrue((self.att_root / "甲/图2.png").is_file())

    def test_node_rename_then_attachment_rename(self):
        self.nodes.update_node(2, {"name": "王五"})
        self.ops.rename("att_img", "图2.png")
        self.assertIn("甲/王五/图2.png", self._text())

    def test_attachment_rename_then_node_rename(self):
        self.ops.rename("att_img", "图2.png")
        self.nodes.update_node(2, {"name": "王五"})
        self.assertIn("甲/王五/图2.png", self._text())

    def test_reference_pair_survives_attachment_rename(self):
        """两栏记录是引用关系的账本：改名只换路径，不能把引用 id 清掉。"""
        self.ops.rename("att_img", "图2.png")
        entry = next(e for e in self.store.raw["attachments"]
                     if e["id"] == "att_board")
        self.assertEqual(entry["attachment_ids"], ["att_img"])
        self.assertEqual(entry["referenced_node_ids"], [2])

    def test_board_rename_moves_search_name(self):
        """白板自己改名：搜索认新板名，旧板名不再命中。"""
        self.ops.rename("att_board", "新板.canvas")
        svc = SearchService(NodeRepo(self.store), ContentRepo(self.store), self.svc)
        self.assertEqual([h["board_name"] for h in svc.query("新板")], ["新板"])
        self.assertFalse([h for h in svc.query("白板")
                          if h.get("board_name") == "白板"])


if __name__ == "__main__":
    unittest.main()

