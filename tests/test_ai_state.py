"""当前状态块：每轮注入的那条 system 消息。

2026-11-19 用户报的四个问题都落在这块：计划执行后它不知道（回执埋在 system_prompt 里
被当背景）、提交时假提交、不知道用户正开着哪一页、聊长了忘记自己说过什么。
这里只钉文案与「有则出现、无则整行不出现」的口径，注入位置在 test_ai_setup 里验。
"""

import unittest

from app.core import ai_state
from app.core.plan_receipt import STATUS_TEXT


def _plan(**patch):
    plan = {"id": "gp-1", "title": "整理情绪标签", "status": "pending",
            "executed_op_ids": [], "apply_errors": []}
    plan.update(patch)
    return plan


class TestStateBlock(unittest.TestCase):
    def test_scope_always_first(self):
        text = ai_state.state_block({"scope": "全库（771 个节点）"})
        self.assertTrue(text.startswith("【当前状态】"))
        self.assertIn("- 范围：全库（771 个节点）", text)

    def test_empty_items_are_omitted_not_written_as_无(self):
        text = ai_state.state_block({"scope": "全库"})
        for word in ("他正开着", "深聊", "计划", "折叠", "无"):
            self.assertNotIn(word, text)

    def test_focus_only_states_location(self):
        text = ai_state.state_block({"scope": "全库",
                                     "focus": "人格库 / 小葵花（id 42）"})
        self.assertIn("- 他正开着这一页：人格库 / 小葵花（id 42）", text)
        # 只告知位置，不额外要求：别在这里长出「请优先处理这个节点」之类
        self.assertEqual(len(text.splitlines()), 3)

    def test_companion_line_says_this_round(self):
        text = ai_state.state_block({"scope": "全库", "companion": True})
        self.assertIn("这一轮按知心朋友说话", text)
        self.assertIn("先查一次再开口", text)

    def test_plan_status_is_rendered(self):
        text = ai_state.state_block({"scope": "全库",
                                     "plans": [_plan(status="executed",
                                                     executed_op_ids=[1, 2, 3])]})
        self.assertIn("gp-1「整理情绪标签」", text)
        self.assertIn(STATUS_TEXT["executed"], text)
        self.assertIn("执行 3 条", text)

    def test_at_most_two_plans(self):
        plans = [_plan(id="gp-1"), _plan(id="gp-2"), _plan(id="gp-3")]
        text = ai_state.state_block({"scope": "全库", "plans": plans})
        self.assertIn("gp-1", text)
        self.assertNotIn("gp-3", text)

    def test_folded_hint_points_at_recall_tool(self):
        text = ai_state.state_block({"scope": "全库", "folded": 24})
        self.assertIn("更早的 24 条已折叠", text)
        self.assertIn("recall_history", text)

    def test_change_line_is_explicit(self):
        text = ai_state.state_block({"scope": "全库", "plans": [_plan()],
                                     "change": "gp-1 已执行"})
        self.assertIn("- 变化：gp-1 已执行", text)


class TestPlanChange(unittest.TestCase):
    def test_no_row_or_no_plan_gives_nothing(self):
        self.assertEqual(ai_state.plan_change(_plan(), None), "")
        self.assertEqual(ai_state.plan_change(None, {"plan_id": "gp-1"}), "")

    def test_other_plan_is_not_a_change(self):
        row = {"plan_id": "gp-9", "plan_status": "pending"}
        self.assertEqual(ai_state.plan_change(_plan(), row), "")

    def test_same_status_is_not_a_change(self):
        row = {"plan_id": "gp-1", "plan_status": "pending"}
        self.assertEqual(ai_state.plan_change(_plan(), row), "")

    def test_pending_to_executed_is_spelled_out(self):
        """用户点完执行，下一轮必须明说「变了」，否则它照上一轮的印象答话。"""
        row = {"plan_id": "gp-1", "plan_status": "pending"}
        text = ai_state.plan_change(_plan(status="executed",
                                          executed_op_ids=[1]), row)
        self.assertIn("待确认", text)
        self.assertIn("已执行", text)
        self.assertIn("已经生效", text)

    def test_undone_gets_its_own_hint(self):
        row = {"plan_id": "gp-1", "plan_status": "executed"}
        text = ai_state.plan_change(_plan(status="undone"), row)
        self.assertIn("已回滚", text)

    def test_row_without_status_is_silent(self):
        """老流水没有 plan_status 字段：不能凭空气断言「变了」。"""
        self.assertEqual(ai_state.plan_change(_plan(), {"plan_id": "gp-1"}), "")


class TestContextMessages(unittest.TestCase):
    def test_summary_goes_before_history(self):
        window = {"summary": "他提过小葵花", "messages": [
            {"role": "user", "content": "后来呢"}]}
        rows = ai_state.context_messages(window)
        self.assertEqual(rows[0]["role"], "system")
        self.assertIn("【本会话前情梗概】", rows[0]["content"])
        self.assertEqual(rows[-1]["content"], "后来呢")

    def test_no_summary_no_extra_system(self):
        rows = ai_state.context_messages({"summary": "", "messages": [
            {"role": "user", "content": "在吗"}]})
        self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
