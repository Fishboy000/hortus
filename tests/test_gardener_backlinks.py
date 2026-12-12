"""改名联动：只改代码块外的 [[旧名]]、范围外只计数、加密笔记拒绝、哈希不符整批中止。

不碰任何真实数据文件；正文都在内存里。
"""

from __future__ import annotations

import unittest

from app.core import gardener_backlinks as backlinks
from app.core import gardener_plan_edit as edit
from app.core.gardener_content_plan import GardenerContentPlan
from app.core.models import Node
from app.errors import AI_BAD_PLAN, AppError
from app.services.gardener_service import GardenerService

OLD, NEW = "旧名", "新名"


class FakeNodes:
    def __init__(self, nodes: list):
        self.nodes = nodes

    def all(self) -> list:
        return self.nodes


class FakeContents:
    def __init__(self, texts: dict):
        self.texts = texts

    def all_texts(self) -> dict:
        return self.texts


class FakeNodeService:
    def __init__(self, texts: dict, nodes: list):
        self.texts = texts
        self.nodes = FakeNodes(nodes)
        self.contents = FakeContents(texts)
        self.writes: list[tuple] = []

    def get_detail(self, node_id: int) -> dict:
        return {"content": self.texts.get(node_id, "")}

    def save_content(self, node_id: int, text: str) -> None:
        self.writes.append((node_id, text))
        self.texts[node_id] = text


class FakeAttachments:
    def index_by_id(self) -> dict:
        return {}


class FakePlans:
    def __init__(self):
        self.added: list[dict] = []

    def add(self, plan: dict) -> None:
        self.added.append(plan)


def make_service(texts: dict, nodes: list, plans=None) -> GardenerService:
    service = GardenerService.__new__(GardenerService)
    service.node_service = FakeNodeService(texts, nodes)
    service.repo = service.node_service.nodes
    service.attachments = FakeAttachments()
    service.content_plan = GardenerContentPlan(service.node_service, service.attachments)
    service.plans = plans or FakePlans()
    return service


NODES = [Node(id=1, name=OLD, type="note"),
         Node(id=2, name="引用者", type="note")]


class TestPrepare(unittest.TestCase):
    def test_only_bracketed_text_inside_code_is_ignored(self):
        body = "`[[旧名]]` 与 [[旧名]]\n```\n[[旧名]]\n```"
        info = backlinks.prepare(OLD, NEW, {
            "allowed": None, "nodes": [Node(id=2, name="引用者")],
            "texts": {2: body}, "update": False})
        self.assertEqual(info["total"], 1)
        self.assertEqual(info["edits"], [])

    def test_bare_words_do_not_count(self):
        info = backlinks.prepare(OLD, NEW, {
            "allowed": None, "nodes": [Node(id=2, name="引用者")],
            "texts": {2: "旧名 出现在裸文本里"}, "update": False})
        self.assertEqual(info["total"], 0)

    def test_outside_scope_counted_but_not_edited(self):
        info = backlinks.prepare(OLD, NEW, {
            "allowed": {1}, "nodes": [Node(id=1, name=OLD), Node(id=2, name="引用者")],
            "texts": {2: "[[旧名]] [[旧名]]"}, "update": True})
        self.assertEqual(info["total"], 0)
        self.assertEqual(info["outside"], 2)
        self.assertEqual(info["edits"], [])

    def test_update_true_builds_hashed_intervals(self):
        info = backlinks.prepare(OLD, NEW, {
            "allowed": None, "nodes": [Node(id=2, name="引用者")],
            "texts": {2: "看 [[旧名]] 吧"}, "update": True})
        item = info["edits"][0]
        self.assertEqual(item["node_id"], 2)
        self.assertEqual(len(item["intervals"]), 1)
        self.assertEqual(item["intervals"][0]["start"], 2)
        self.assertNotEqual(item["before_hash"], item["after_hash"])

    def test_encrypted_in_scope_blocks_update(self):
        node = Node(id=3, name="加密", type="note", is_encrypted=True)
        with self.assertRaises(AppError) as raised:
            backlinks.prepare(OLD, NEW, {
                "allowed": None, "nodes": [node], "texts": {}, "update": True})
        self.assertEqual(raised.exception.code, AI_BAD_PLAN)
        self.assertIn("加密", raised.exception.message)

    def test_encrypted_is_only_counted_when_not_updating(self):
        node = Node(id=3, name="加密", type="note", is_encrypted=True)
        info = backlinks.prepare(OLD, NEW, {
            "allowed": None, "nodes": [node], "texts": {}, "update": False})
        self.assertEqual(info["locked"], 1)
        self.assertEqual(info["total"], 0)

    def test_too_many_links_refused(self):
        node = Node(id=2, name="引用者")
        body = "[[旧名]] " * (backlinks.MAX_LINKS + 1)
        with self.assertRaises(AppError) as raised:
            backlinks.prepare(OLD, NEW, {
                "allowed": None, "nodes": [node], "texts": {2: body}, "update": True})
        self.assertEqual(raised.exception.code, "AI_LIMIT_EXCEEDED")


class TestRewriteAndWrite(unittest.TestCase):
    def test_rewrite_right_to_left(self):
        body = "a [[旧名]] b [[旧名]] c"
        intervals = [{"start": 2, "end": 8}, {"start": 11, "end": 17}]
        self.assertEqual(backlinks.rewrite(body, intervals, "[[新名]]"),
                         "a [[新名]] b [[新名]] c")

    def _edits(self) -> tuple[FakeNodeService, dict, dict]:
        service = FakeNodeService({2: "x [[旧名]] y"}, [Node(id=2, name="引用者")])
        info = backlinks.prepare(OLD, NEW, {
            "allowed": None, "nodes": service.nodes.all(),
            "texts": service.texts, "update": True})
        op = {"name": NEW, "node_name": OLD, "backlinks": info["edits"]}
        return service, op, {}

    def test_apply_writes_new_name(self):
        service, op, base = self._edits()
        backlinks.apply(service, op, base)
        self.assertEqual(service.writes[0][1], "x [[新名]] y")
        self.assertEqual(base["2"], backlinks.pplan.hash_text("x [[新名]] y"))

    def test_apply_aborts_before_any_write_on_hash_mismatch(self):
        service, op, base = self._edits()
        service.texts[2] = service.texts[2] + " 手改"
        with self.assertRaises(AppError) as raised:
            backlinks.apply(service, op, base)
        self.assertEqual(raised.exception.code, "AI_PLAN_STALE")
        self.assertEqual(service.writes, [])

    def test_undo_restores_old_name(self):
        service, op, base = self._edits()
        backlinks.apply(service, op, base)
        action = {"name": OLD, "new_name": NEW, "backlinks": op["backlinks"]}
        backlinks.undo(service, action, base)
        self.assertEqual(service.writes[-1][1], "x [[旧名]] y")

    def test_undo_refuses_when_body_edited_after_execute(self):
        service, op, base = self._edits()
        backlinks.apply(service, op, base)
        service.texts[2] = service.texts[2] + " 又手改"
        action = {"name": OLD, "new_name": NEW, "backlinks": op["backlinks"]}
        with self.assertRaises(AppError) as raised:
            backlinks.undo(service, action, base)
        self.assertEqual(raised.exception.code, "AI_PLAN_STALE")


class TestBatchRebase(unittest.TestCase):
    """同一篇被本批多条改名命中：不能拿计划时刻的快照去比后面几条。"""

    BODY = "记 [[甲]] 与 [[乙]] 还有 [[丙]] 三篇"

    def _setup(self) -> tuple[FakeNodeService, list, dict]:
        nodes = [Node(id=1, name="甲"), Node(id=2, name="乙"),
                 Node(id=3, name="丙"), Node(id=9, name="索引")]
        service = FakeNodeService({9: self.BODY}, nodes)
        ops = []
        for node_id, old, new in ((1, "甲", "甲二号"), (2, "乙", "乙二号"),
                                  (3, "丙", "丙三号")):
            info = backlinks.prepare(old, new, {
                "allowed": None, "nodes": nodes, "texts": service.texts,
                "update": True})
            ops.append({"name": new, "node_name": old, "backlinks": info["edits"]})
        return service, ops, {}

    def test_three_renames_on_one_body_all_succeed(self):
        service, ops, base = self._setup()
        for op in ops:
            backlinks.apply(service, op, base)
        self.assertEqual(service.texts[9], "记 [[甲二号]] 与 [[乙二号]] 还有 [[丙三号]] 三篇")
        self.assertEqual(len(service.writes), 3)

    def test_later_op_still_aborts_on_real_edit(self):
        service, ops, base = self._setup()
        backlinks.apply(service, ops[0], base)
        service.texts[9] = service.texts[9] + " 手改"
        with self.assertRaises(AppError) as raised:
            backlinks.apply(service, ops[1], base)
        self.assertEqual(raised.exception.code, "AI_PLAN_STALE")

    def test_base_survives_json_round_trip(self):
        """基线要能落盘再读回（撤销预检读的就是盘上那份，键已全是字符串）。"""
        import json
        service, ops, base = self._setup()
        backlinks.apply(service, ops[0], base)
        base = json.loads(json.dumps(base))
        backlinks.apply(service, ops[1], base)
        backlinks.apply(service, ops[2], base)
        self.assertIn("[[甲二号]]", service.texts[9])
        self.assertIn("[[丙三号]]", service.texts[9])

    def test_undo_batch_restores_original(self):
        service, ops, base = self._setup()
        for op in ops:
            backlinks.apply(service, op, base)
        for op in reversed(ops):
            backlinks.undo(service, {"name": op["node_name"], "new_name": op["name"],
                                     "backlinks": op["backlinks"]}, base)
        self.assertEqual(service.texts[9], self.BODY)

    def test_undo_precheck_uses_final_hash(self):
        service, ops, base = self._setup()
        for op in ops:
            backlinks.apply(service, op, base)
        nodes = {9: {"content_hash": base["9"]}}
        conflict = edit._backlink_conflict(ops[0], nodes, base)
        self.assertIsNone(conflict)
        nodes[9]["content_hash"] = "被手改过"
        self.assertIsNotNone(edit._backlink_conflict(ops[0], nodes, base))



class TestUndoConflict(unittest.TestCase):
    def test_changed_backlink_body_blocks_whole_batch(self):
        op = {"id": "op1", "kind": edit.KIND_RENAME_NODE, "node_id": 1,
              "name": NEW, "undo": {"name": OLD},
              "backlinks": [{"node_id": 2, "intervals": [], "after_hash": "h2"}]}
        nodes = {1: {"name": NEW}, 2: {"content_hash": "other"}}
        conflict, action = edit.undo_step(op, nodes, {})
        self.assertIsNotNone(conflict)
        self.assertIsNone(action)

    def test_matching_hash_returns_undo_action(self):
        op = {"id": "op1", "kind": edit.KIND_RENAME_NODE, "node_id": 1,
              "name": NEW, "undo": {"name": OLD},
              "backlinks": [{"node_id": 2, "intervals": [], "after_hash": "h2"}]}
        nodes = {1: {"name": NEW}, 2: {"content_hash": "h2"}}
        conflict, action = edit.undo_step(op, nodes, {})
        self.assertIsNone(conflict)
        self.assertEqual(action["name"], OLD)
        self.assertEqual(action["backlinks"], op["backlinks"])


class TestBuildPlanRename(unittest.TestCase):
    def test_update_backlinks_records_edits_and_count(self):
        service = make_service({2: "看 [[旧名]]"}, list(NODES))
        out = service.build_plan("gardener", [{
            "kind": "rename_node", "node_id": 1, "name": NEW, "update_backlinks": True}],
            {"mode": "all"})
        op = out["ops"][0]
        self.assertEqual(op["backlink_total"], 1)
        self.assertEqual(op["backlinks"][0]["node_id"], 2)
        self.assertIn("已同步 1 处", op["label"])

    def test_default_does_not_edit_and_warns(self):
        service = make_service({2: "看 [[旧名]]"}, list(NODES))
        out = service.build_plan("gardener", [
            {"kind": "rename_node", "node_id": 1, "name": NEW}], {"mode": "all"})
        op = out["ops"][0]
        self.assertNotIn("backlinks", op)
        self.assertEqual(op["backlink_total"], 1)
        self.assertIn("将产生 1 处断链", op["label"])

    def test_duplicate_new_name_refused(self):
        nodes = list(NODES) + [Node(id=3, name=NEW, type="note")]
        service = make_service({}, nodes)
        out = service.build_plan("gardener", [
            {"kind": "rename_node", "node_id": 1, "name": NEW}], {"mode": "all"})
        self.assertEqual(out["ops"], [])
        self.assertIn("同名", out["rejects"][0]["reason"])


if __name__ == "__main__":
    unittest.main()
