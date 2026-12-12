"""dry_run 预览与单计划体积预算：无状态、片段截断、超预算转拒绝。

全部使用轻量假对象，不碰真实 ai_plans.json / node_contents.json。
"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from app.config import CONFIG
from app.core import gardener_plan as gp
from app.core import gardener_preview as gpv
from app.core.gardener_content_plan import GardenerContentPlan
from app.core.models import Node
from app.services.gardener_service import GardenerService


class FakeNodeService:
    def __init__(self, contents: dict):
        self.contents = contents

    def get_detail(self, node_id: int) -> dict:
        return {"content": self.contents.get(node_id, "")}


class FakeRepo:
    def __init__(self, nodes: list):
        self.nodes = nodes

    def all(self) -> list:
        return self.nodes


class FakeAttachments:
    def index_by_id(self) -> dict:
        return {}


class FakePlans:
    def __init__(self):
        self.added: list[dict] = []

    def add(self, plan: dict) -> None:
        self.added.append(plan)


def make_service(contents=None, plans=None) -> GardenerService:
    service = GardenerService.__new__(GardenerService)
    service.repo = FakeRepo([Node(id=1, name="笔记", type="note")])
    service.node_service = FakeNodeService(contents or {1: "正文"})
    service.attachments = FakeAttachments()
    service.content_plan = GardenerContentPlan(service.node_service, service.attachments)
    service.plans = plans or FakePlans()
    return service


APPEND = {"kind": "append_content", "node_id": 1, "text": "追加", "reason": "r"}


class TestMoveNamedParent(unittest.TestCase):
    """move_node 的父节点可以写名字：同批新建优先，其次全库唯一名。"""

    def setUp(self):
        self.service = make_service({1: "正文"})
        self.service.repo.nodes.append(Node(id=7, name="要移的", type="note"))

    def build(self, ops):
        return self.service.build_plan("gardener", ops, {"mode": "all"})

    def test_move_into_same_batch_new_node(self):
        plan = self.build([
            {"kind": "create_node", "name": "新夹", "type": "folder", "reason": "r"},
            {"kind": "move_node", "node_id": 7, "to_parent_id": "新夹", "reason": "r"}])
        move = plan["ops"][1]
        self.assertEqual(move["to_parent_ref"], plan["ops"][0]["aref"])
        self.assertEqual(move["to_parent_ref_name"], "新夹")
        self.assertIn("新建的「新夹」（同批）", move["label"])

    def test_move_to_unique_existing_name(self):
        plan = self.build(
            [{"kind": "move_node", "node_id": 7, "to_parent_id": "笔记", "reason": "r"}])
        self.assertEqual(plan["ops"][0]["to_parent_id"], 1)
        self.assertIn("→ 笔记", plan["ops"][0]["label"])

    def test_move_to_ambiguous_name_is_rejected(self):
        self.service.repo.nodes.append(Node(id=8, name="笔记", type="note"))
        plan = self.build(
            [{"kind": "move_node", "node_id": 7, "to_parent_id": "笔记", "reason": "r"}])
        self.assertEqual(plan["ops"], [])
        self.assertIn("2 个同名节点", plan["rejects"][0]["reason"])


class TestPureCreatePlan(unittest.TestCase):
    """出计划前的检索门槛：纯新建不需要先查库。"""

    def test_all_creates_with_root_or_name_parent(self):
        self.assertTrue(gp.pure_create_plan([
            {"kind": "create_node", "name": "周末计划", "type": "note", "text": "正文"},
            {"kind": "create_node", "name": "子项", "parent_id": "周末计划"}]))

    def test_any_other_kind_or_numeric_parent_needs_read(self):
        self.assertFalse(gp.pure_create_plan(
            [{"kind": "add_tag", "node_id": 1, "tag": "情绪"}]))
        self.assertFalse(gp.pure_create_plan(
            [{"kind": "create_node", "name": "子项", "parent_id": 12}]))
        self.assertFalse(gp.pure_create_plan([]))


class TestBudget(unittest.TestCase):
    def test_op_size_counts_base_len_twice(self):
        plain = {"kind": "replace_content", "strong": "x" * 10}
        longer = dict(plain, base_len=100)
        self.assertGreaterEqual(gpv.op_size(longer) - gpv.op_size(plain), 200)

    def test_fit_budget_moves_overflow_to_rejects(self):
        ops = [{"kind": "move_node", "id": "op1", "x": "a" * 80},
               {"kind": "move_node", "id": "op2", "x": "b" * 80}]
        kept, rejects = gpv.fit_budget(ops, [], 150)
        self.assertEqual([op["id"] for op in kept], ["op1"])
        self.assertEqual(rejects[0]["kind"], "move_node")
        self.assertIn("体积预算", rejects[0]["reason"])

    def test_fit_budget_reassigns_ids(self):
        ops = [{"kind": "move_node", "id": "op9"}]
        kept, _ = gpv.fit_budget(ops, [], 10_000)
        self.assertEqual(kept[0]["id"], "op1")

    def test_fit_budget_reject_locates_model_index_and_target(self):
        ops = [{"kind": "move_node", "id": "op1", "x": "a" * 80, "_idx": 3},
               {"kind": "move_node", "id": "op2", "x": "b" * 80, "_idx": 4, "_sub": 2}]
        kept, rejects = gpv.fit_budget(ops, [], 150)
        self.assertEqual(len(kept), 1)
        self.assertEqual(rejects[0]["index"], 4)
        self.assertEqual(rejects[0]["sub"], 2)
        self.assertNotIn("_idx", kept[0])
        self.assertNotIn("_sub", kept[0])


class TestRender(unittest.TestCase):
    def test_never_returns_plan_id(self):
        plan = {"id": "gp-1", "scope_text": "全库", "ops": [], "rejects": [],
                "status": "pending"}
        out = gpv.render(plan)
        self.assertNotIn("id", out)
        self.assertNotIn("status", out)
        self.assertTrue(out["dry_run"])

    def test_truncates_detail_and_reports_omitted(self):
        ops = [{"kind": "move_node", "id": f"op{i}", "label": "移动"} for i in range(15)]
        out = gpv.render({"ops": ops, "rejects": []})
        self.assertEqual(len(out["ops"]), gpv.MAX_DETAIL)
        self.assertEqual(out["omitted_ops"], 15 - gpv.MAX_DETAIL)
        self.assertTrue(out["truncated"])
        self.assertEqual(out["accepted"], 15)

    def test_reject_detail_is_truncated_too(self):
        rejects = [{"index": i, "reason": "r"} for i in range(15)]
        out = gpv.render({"ops": [], "rejects": rejects})
        self.assertEqual(len(out["rejects"]), gpv.MAX_DETAIL)
        self.assertTrue(out["truncated"])

    def test_patch_snippets_are_clipped(self):
        op = {"kind": "patch_content", "old_text": "旧" * 200, "new_text": "新" * 200}
        row = gpv.render({"ops": [op], "rejects": []})["ops"][0]
        self.assertTrue(row["before"].endswith("…"))
        self.assertTrue(row["after"].endswith("…"))
        self.assertEqual(len(row["before"]), gpv.SNIPPET + 1)

    def test_deleting_patch_says_delete(self):
        op = {"kind": "patch_content", "old_text": "旧", "new_text": ""}
        row = gpv.render({"ops": [op], "rejects": []})["ops"][0]
        self.assertTrue(row["after"].startswith("（删除"))

    def test_link_snippets_show_targets(self):
        row = gpv.render({"ops": [{"kind": "fix_link", "from_target": "旧", "to_target": "新"}],
                          "rejects": []})["ops"][0]
        self.assertEqual(row["before"], "[[旧]]")
        self.assertEqual(row["after"], "[[新]]")


class TestBuildPlanPersist(unittest.TestCase):
    def test_dry_run_does_not_touch_plan_store(self):
        plans = FakePlans()
        service = make_service(plans=plans)
        out = service.build_plan("gardener", [APPEND], {"mode": "all"}, {"dry_run": True})
        self.assertTrue(out["dry_run"])
        self.assertEqual(out["accepted"], 1)
        self.assertEqual(plans.added, [])
        self.assertNotIn("id", out)

    def test_persist_still_returns_plan_view(self):
        plans = FakePlans()
        service = make_service(plans=plans)
        out = service.build_plan("gardener", [APPEND], {"mode": "all"})
        self.assertEqual(len(plans.added), 1)
        self.assertTrue(out["id"].startswith("gp-"))
        self.assertEqual(out["status"], "pending")

    def test_persisted_plan_carries_session_but_view_hides_it(self):
        plans = FakePlans()
        service = make_service(plans=plans)
        out = service.build_plan("gardener", [APPEND], {"mode": "all"},
                                 {"session": "sess-x"})
        self.assertEqual(plans.added[0]["session"], "sess-x")
        self.assertNotIn("session", out)

    def test_dry_run_reports_budget_rejects(self):
        service = make_service()
        with patch.dict(CONFIG, {"ai_plan_max_bytes": 10}):
            out = service.build_plan("gardener", [APPEND], {"mode": "all"}, {"dry_run": True})
        self.assertEqual(out["accepted"], 0)
        self.assertIn("体积预算", out["rejects"][0]["reason"])
        self.assertEqual(out["rejects"][0]["index"], 1)
        self.assertEqual(out["rejects"][0]["target_id"], 1)

    def test_dry_run_keeps_rejection_reasons(self):
        service = make_service()
        out = service.build_plan("gardener", [
            {"kind": "append_content", "node_id": 404, "text": "x", "reason": "r"}
        ], {"mode": "all"}, {"dry_run": True})
        self.assertEqual(out["accepted"], 0)
        self.assertGreaterEqual(out["rejected"], 1)


class TestOpLimits(unittest.TestCase):
    def test_limits_come_from_config(self):
        limits = gp.op_limits(CONFIG)
        self.assertEqual(limits["content"], CONFIG["ai_max_ops_content"])
        self.assertEqual(limits["structure"], CONFIG["ai_max_ops_structure"])

    def test_shape_reject_keeps_model_index_and_target(self):
        usable, rejects = gp.sanitize_ops([
            {"kind": "move_node", "node_id": 1, "to_parent_id": None, "reason": "r"},
            {"kind": "move_node", "node_id": 5, "to_parent_id": "abc", "reason": "r"}], 60)
        self.assertEqual(usable[0]["node_id"], 1)
        self.assertEqual(rejects[0]["index"], 2)
        self.assertEqual(rejects[0]["target_id"], 5)
        self.assertNotIn("sub", rejects[0])

    def test_non_object_reject_has_no_target(self):
        _, rejects = gp.sanitize_ops(["不是对象"], 60)
        self.assertEqual(rejects[0]["index"], 1)
        self.assertNotIn("target_id", rejects[0])

    def test_content_and_structure_are_counted_separately(self):
        raw = ([{"kind": "move_node", "node_id": i, "to_parent_id": None, "reason": "r"}
                for i in range(1, 3)]
               + [{"kind": "append_content", "node_id": 1, "text": "x", "reason": "r"}])
        usable, rejects = gp.sanitize_ops(raw, {"content": 1, "structure": 1})
        self.assertEqual(len(usable), 2)
        self.assertIn("结构类", rejects[0]["reason"])


if __name__ == "__main__":
    unittest.main()
