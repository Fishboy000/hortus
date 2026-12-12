"""ai_status 计划摘要的纯函数单测：长文本截断、undo 收口、字段透传与无副作用。

摘要只影响前端展示，完整计划与撤销快照留在服务端，所以这里全部用合成字典，
不碰真实库、不生成计划。
"""

from __future__ import annotations

import copy
import unittest

from app.core import gardener_plan_brief as pb


def _text(n: int) -> str:
    return "字" * n


def _op(op_id: str = "op1", status: str = "pending", **fields):
    op = {"id": op_id, "kind": "rename_node", "status": status, "node_id": 7}
    op.update(fields)
    return op


def _plan(ops, status: str = "pending", **extra):
    plan = {"id": "p1", "title": "计划", "summary": "摘要", "agent_id": "gardener",
            "scope_text": "当前子树", "created_at": "2026-11-05T10:00:00",
            "status": status, "ops": ops, "rejects": [],
            "executed_at": "", "executed_op_ids": [], "apply_errors": [],
            "undo_conflicts": [], "undo_errors": [], "undone_at": ""}
    plan.update(extra)
    return plan


class TestFieldContract(unittest.TestCase):
    def test_snippet_and_fields_are_pinned(self):
        self.assertEqual(pb.SNIPPET, 160)
        self.assertEqual(set(pb.LONG_TEXT_FIELDS),
                         {"old_text", "new_text", "text", "anchor_text",
                          "from_target", "to_target", "target"})


class TestClipBoundary(unittest.TestCase):
    """159 / 160 / 161 三个边界，七个长文本字段逐个覆盖。"""

    def test_159_chars_kept(self):
        for field in pb.LONG_TEXT_FIELDS:
            with self.subTest(field=field):
                text = _text(159)
                out = pb.plan_brief(_plan([_op(**{field: text})]))["ops"][0]
                self.assertEqual(out[field], text)
                self.assertNotIn("truncated", out)

    def test_160_chars_kept(self):
        for field in pb.LONG_TEXT_FIELDS:
            with self.subTest(field=field):
                text = _text(160)
                out = pb.plan_brief(_plan([_op(**{field: text})]))["ops"][0]
                self.assertEqual(out[field], text)
                self.assertNotIn("truncated", out)

    def test_161_chars_clipped(self):
        for field in pb.LONG_TEXT_FIELDS:
            with self.subTest(field=field):
                text = _text(161)
                out = pb.plan_brief(_plan([_op(**{field: text})]))["ops"][0]
                self.assertEqual(out[field], text[:160])
                self.assertEqual(len(out[field]), 160)
                self.assertIs(out["truncated"], True)

    def test_only_long_field_is_clipped(self):
        out = pb.plan_brief(_plan([_op(old_text=_text(161), new_text=_text(160),
                                      text=_text(5))]))["ops"][0]
        self.assertEqual(out["old_text"], _text(160))
        self.assertEqual(out["new_text"], _text(160))
        self.assertEqual(out["text"], _text(5))
        self.assertIs(out["truncated"], True)

    def test_all_seven_fields_clip_together(self):
        fields = {f: _text(200) for f in pb.LONG_TEXT_FIELDS}
        out = pb.plan_brief(_plan([_op(**fields)]))["ops"][0]
        for field in pb.LONG_TEXT_FIELDS:
            self.assertEqual(out[field], _text(160))
        self.assertIs(out["truncated"], True)

    def test_ops_are_clipped_independently(self):
        view = pb.plan_brief(_plan([_op(old_text=_text(161)),
                                    _op("op2", old_text=_text(10))]))
        self.assertIs(view["ops"][0]["truncated"], True)
        self.assertNotIn("truncated", view["ops"][1])


class TestNonStringAndEmpty(unittest.TestCase):
    def test_none_kept(self):
        out = pb.plan_brief(_plan([_op(**{f: None for f in pb.LONG_TEXT_FIELDS})]))["ops"][0]
        for field in pb.LONG_TEXT_FIELDS:
            self.assertIsNone(out[field])
        self.assertNotIn("truncated", out)

    def test_empty_string_kept(self):
        out = pb.plan_brief(_plan([_op(**{f: "" for f in pb.LONG_TEXT_FIELDS})]))["ops"][0]
        for field in pb.LONG_TEXT_FIELDS:
            self.assertEqual(out[field], "")
        self.assertNotIn("truncated", out)

    def test_non_string_types_kept_verbatim(self):
        values = [123, ["x"], {"a": "b"}, True]
        for value in values:
            with self.subTest(value=value):
                out = pb.plan_brief(_plan([_op(**{f: value
                                                  for f in pb.LONG_TEXT_FIELDS})]))["ops"][0]
                for field in pb.LONG_TEXT_FIELDS:
                    self.assertEqual(out[field], value)
                self.assertNotIn("truncated", out)

    def test_missing_long_fields_stay_absent(self):
        out = pb.plan_brief(_plan([_op()]))["ops"][0]
        for field in pb.LONG_TEXT_FIELDS:
            self.assertNotIn(field, out)
        self.assertNotIn("truncated", out)


class TestUndoSummary(unittest.TestCase):
    def test_undo_detail_is_removed(self):
        out = pb.plan_brief(_plan([_op(undo={"before_hash": "h", "intervals": [[1, 2]]})]))["ops"][0]
        self.assertNotIn("undo", out)
        self.assertIn("undo_summary", pb.plan_brief(_plan([_op()])))

    def test_none_executed(self):
        view = pb.plan_brief(_plan([_op("a"), _op("b")], status="pending"))
        self.assertEqual(view["undo_summary"], {"count": 0, "available": False})

    def test_all_executed(self):
        ops = [_op(f"a{i}", status="executed") for i in range(3)]
        view = pb.plan_brief(_plan(ops, status="executed"))
        self.assertEqual(view["undo_summary"], {"count": 3, "available": True})

    def test_partially_executed(self):
        ops = [_op("a", status="executed"), _op("b", status="failed"),
               _op("c", status="pending")]
        view = pb.plan_brief(_plan(ops, status="executed"))
        self.assertEqual(view["undo_summary"], {"count": 1, "available": True})

    def test_executed_plan_without_executed_op(self):
        view = pb.plan_brief(_plan([_op("a")], status="executed"))
        self.assertEqual(view["undo_summary"], {"count": 0, "available": False})

    def test_undone_plan_is_not_available(self):
        view = pb.plan_brief(_plan([_op("a", status="undone")], status="undone"))
        self.assertEqual(view["undo_summary"], {"count": 0, "available": False})

    def test_empty_ops(self):
        view = pb.plan_brief(_plan([], status="executed"))
        self.assertEqual(view["undo_summary"], {"count": 0, "available": False})


class TestPassthrough(unittest.TestCase):
    def test_plan_fields_passthrough(self):
        plan = _plan([], status="executed", executed_at="2026-11-05T11:00:00",
                     executed_op_ids=["a"], apply_errors=[{"op_id": "b"}],
                     rejects=[{"index": 0, "reason": "越界"}],
                     undo_conflicts=[{"op_id": "a"}], undo_errors=[{"op_id": "c"}])
        view = pb.plan_brief(plan)
        for key in ("id", "title", "summary", "agent_id", "scope_text", "created_at",
                    "status", "rejects", "executed_at", "executed_op_ids",
                    "apply_errors", "undo_conflicts", "undo_errors", "undone_at"):
            self.assertEqual(view[key], plan[key], key)

    def test_op_fields_passthrough(self):
        op = _op("op1", status="executed", node_name="旧名", label="改名",
                 reasons=[{"code": "AI_BAD_PLAN"}], old_text="短文本")
        out = pb.plan_brief(_plan([op]))["ops"][0]
        for key in ("id", "kind", "status", "node_id", "node_name", "label",
                    "reasons", "old_text"):
            self.assertEqual(out[key], op[key], key)

    def test_rejects_are_not_shared(self):
        rejects = [{"index": 0, "reason": "越界"}]
        view = pb.plan_brief(_plan([], rejects=rejects))
        view["rejects"].append({"index": 1})
        self.assertEqual(rejects, [{"index": 0, "reason": "越界"}])


class TestPureFunction(unittest.TestCase):
    def test_input_plan_is_not_mutated(self):
        op = _op(old_text=_text(200), new_text=_text(200),
                 undo={"before_hash": "h", "intervals": [[1, 2]]})
        plan = _plan([op], status="executed", rejects=[{"index": 0}])
        snapshot = copy.deepcopy(plan)
        pb.plan_brief(plan)
        self.assertEqual(plan, snapshot)
        self.assertIn("undo", plan["ops"][0])

    def test_returned_ops_are_copies(self):
        op = _op(old_text="短")
        plan = _plan([op])
        out = pb.plan_brief(plan)["ops"][0]
        out["old_text"] = "改过"
        self.assertEqual(op["old_text"], "短")
