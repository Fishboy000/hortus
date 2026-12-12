"""园丁正文定点编辑（patch_content）单测：把「找不到 / 歧义 / 越界 / 空操作 /
只命中代码块 / 加密节点」全部钉死。全部纯函数或轻量假对象，不碰真实数据。"""

from __future__ import annotations

import unittest

from app.core import gardener_plan as gp
from app.core import gardener_plan_patch as pp
from app.core.gardener_content_plan import GardenerContentPlan
from app.core.gardener_context import PlanCtx
from app.core.models import Node
from app.errors import (AI_PATCH_AMBIGUOUS, AI_PATCH_EMPTY, AI_PATCH_NOT_FOUND,
                        AI_PATCH_ONLY_CODE, AI_PATCH_RANGE, AppError)
from app.services.gardener_service import GardenerService


class TestPatchShape(unittest.TestCase):
    def test_accepts_exact_fields(self):
        op, problem = pp.shape(pp.KIND_PATCH, {
            "node_id": 7, "old_text": "旧", "new_text": "新", "reason": "r"})
        self.assertIsNone(problem)
        self.assertEqual(op["old_text"], "旧")
        self.assertEqual(op["new_text"], "新")
        self.assertIsNone(op["occurrence"])

    def test_keeps_whitespace_untouched(self):
        op, problem = pp.shape(pp.KIND_PATCH, {
            "node_id": 7, "old_text": "  旧  ", "new_text": ""})
        self.assertIsNone(problem)
        self.assertEqual(op["old_text"], "  旧  ")     # 不 strip
        self.assertEqual(op["new_text"], "")           # 空串 = 删除片段

    def test_rejects_empty_old_text(self):
        _, problem = pp.shape(pp.KIND_PATCH, {"node_id": 7, "old_text": "", "new_text": "x"})
        self.assertIn("old_text", problem["reason"])

    def test_rejects_missing_new_text(self):
        _, problem = pp.shape(pp.KIND_PATCH, {"node_id": 7, "old_text": "旧"})
        self.assertIn("new_text", problem["reason"])

    def test_rejects_zero_occurrence(self):
        _, problem = pp.shape(pp.KIND_PATCH, {
            "node_id": 7, "old_text": "旧", "new_text": "新", "occurrence": 0})
        self.assertIn("0", problem["reason"])

    def test_rejects_bad_occurrence(self):
        for value in (-1, "abc", 1.5, True):
            _, problem = pp.shape(pp.KIND_PATCH, {
                "node_id": 7, "old_text": "旧", "new_text": "新", "occurrence": value})
            self.assertIsNotNone(problem, value)

    def test_accepts_all_and_digit_string(self):
        op, _ = pp.shape(pp.KIND_PATCH, {
            "node_id": 7, "old_text": "旧", "new_text": "新", "occurrence": "all"})
        self.assertEqual(op["occurrence"], "all")
        op, _ = pp.shape(pp.KIND_PATCH, {
            "node_id": 7, "old_text": "旧", "new_text": "新", "occurrence": "3"})
        self.assertEqual(op["occurrence"], 3)


class TestPatchLocate(unittest.TestCase):
    def test_finds_every_outside_code_match(self):
        text = "甲 乙 甲"
        self.assertEqual(pp.locate(text, "甲"), [0, 4])

    def test_not_found_is_distinct(self):
        with self.assertRaises(AppError) as ctx:
            pp.locate("正文", "找不到")
        self.assertEqual(ctx.exception.code, AI_PATCH_NOT_FOUND)

    def test_only_in_code_block_is_refused(self):
        text = "示例：\n```\n[[张三]]\n```\n正文"
        with self.assertRaises(AppError) as ctx:
            pp.locate(text, "[[张三]]")
        self.assertEqual(ctx.exception.code, AI_PATCH_ONLY_CODE)

    def test_inline_code_is_refused(self):
        with self.assertRaises(AppError) as ctx:
            pp.locate("用 `甲` 做例子", "甲")
        self.assertEqual(ctx.exception.code, AI_PATCH_ONLY_CODE)

    def test_mixed_code_and_body_only_returns_body(self):
        text = "`甲`\n正文也有甲"
        self.assertEqual(pp.locate(text, "甲"), [8])

    def test_non_overlapping(self):
        self.assertEqual(pp.locate("aaa", "aa"), [0])


class TestPatchSelectAndApply(unittest.TestCase):
    def test_default_requires_unique(self):
        starts = [0, 5]
        with self.assertRaises(AppError) as ctx:
            pp.select(starts, None)
        self.assertEqual(ctx.exception.code, AI_PATCH_AMBIGUOUS)

    def test_occurrence_is_one_based(self):
        self.assertEqual(pp.select([0, 5], 1), [0])
        self.assertEqual(pp.select([0, 5], 2), [5])

    def test_occurrence_out_of_range(self):
        with self.assertRaises(AppError) as ctx:
            pp.select([0], 2)
        self.assertEqual(ctx.exception.code, AI_PATCH_RANGE)

    def test_all_replaces_every_match(self):
        result, intervals = pp.apply("甲 乙 甲", [0, 4], "甲", "丙")
        self.assertEqual(result, "丙 乙 丙")
        self.assertEqual([it["start"] for it in intervals], [0, 4])

    def test_delete_fragment(self):
        result, intervals = pp.apply("前-中-后", [1], "-中", "")
        self.assertEqual(result, "前-后")
        self.assertEqual(intervals, [{"start": 1, "length": 0}])

    def test_no_change_is_rejected(self):
        with self.assertRaises(AppError) as ctx:
            pp.apply("甲", [0], "甲", "甲")
        self.assertEqual(ctx.exception.code, AI_PATCH_EMPTY)

    def test_intervals_rebuild_original_in_reverse(self):
        """撤销口径：结果哈希对上后，按区间逆序还原必须逐字回到原文。"""
        original = "左 甲 中 甲 右"
        starts = pp.locate(original, "甲")
        result, intervals = pp.apply(original, starts, "甲", "长文本")
        text = result
        for interval in reversed(intervals):
            start, length = interval["start"], interval["length"]
            text = text[:start] + "甲" + text[start + length:]
        self.assertEqual(text, original)


class TestPatchPlanIntegration(unittest.TestCase):
    def test_kind_is_registered(self):
        usable, rejects = gp.sanitize_ops([{
            "kind": pp.KIND_PATCH, "node_id": 7, "old_text": "旧",
            "new_text": "新", "reason": "依据"}], 60)
        self.assertEqual(rejects, [])
        self.assertEqual(usable[0]["id"], "op1")
        self.assertEqual(usable[0]["kind"], pp.KIND_PATCH)
        self.assertIn(pp.KIND_PATCH, gp.KINDS)

    def test_signature_distinguishes_targets(self):
        base = {"kind": pp.KIND_PATCH, "node_id": 7, "old_text": "旧", "new_text": "新"}
        self.assertNotEqual(pp.signature(dict(base, occurrence=1)),
                            pp.signature(dict(base, occurrence=2)))


class FakeNodeService:
    def __init__(self, contents: dict):
        self.contents = contents

    def get_detail(self, node_id: int) -> dict:
        return {"content": self.contents.get(node_id, "")}


def make_service(contents: dict) -> GardenerService:
    service = GardenerService.__new__(GardenerService)
    service.node_service = FakeNodeService(contents)
    service.content_plan = GardenerContentPlan(service.node_service, None)
    return service


class TestPatchEnrich(unittest.TestCase):
    def setUp(self):
        self.node = Node(id=1, name="测试笔记", type="note")
        self.ctx = PlanCtx(None, [self.node], {})

    def test_encrypted_node_is_refused(self):
        locked = Node(id=1, name="加密", type="note", is_encrypted=True)
        ctx = PlanCtx(None, [locked], {})
        service = make_service({1: "旧片段"})
        op = {"kind": pp.KIND_PATCH, "node_id": 1, "old_text": "旧",
              "new_text": "新", "occurrence": None}
        with self.assertRaises(AppError) as raised:
            service._enrich_inline(ctx, op)
        self.assertIn("加密", raised.exception.message)

    def test_ambiguous_is_refused_at_plan_stage(self):
        service = make_service({1: "甲 甲"})
        op = {"kind": pp.KIND_PATCH, "node_id": 1, "old_text": "甲",
              "new_text": "乙", "occurrence": None}
        with self.assertRaises(AppError) as raised:
            service._enrich_inline(self.ctx, op)
        self.assertEqual(raised.exception.code, AI_PATCH_AMBIGUOUS)

    def test_deletion_label_is_explicit(self):
        service = make_service({1: "前-中-后"})
        op = {"kind": pp.KIND_PATCH, "node_id": 1, "old_text": "-中",
              "new_text": "", "occurrence": None}
        service._enrich_inline(self.ctx, op)
        self.assertIn("删除片段", op["label"])
        self.assertNotIn("改写", op["label"])


if __name__ == "__main__":
    unittest.main()
