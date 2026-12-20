"""循环骨架：什么时候停、假提交要不要补一轮、轮数用完怎么收口。

这些分支原来长在 ai_service 里，只能整条链路跑；搬进 core 之后可以用假客户端单独钉。
"""

import unittest

from app.core.ai_turn import TurnLoop
from app.errors import AppError

CLAIM = "计划已提交，计划码 gp-abc（3 项）"


class _Client:
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def chat(self, messages, tools):
        self.seen.append(list(messages))
        if not self.replies:
            raise AssertionError("模型被多问了一轮")
        return self.replies.pop(0)


def _hooks(claimed=None, calls=None):
    calls = calls if calls is not None else []
    return {
        "step": lambda label, detail="": None,
        "run_calls": lambda messages, tools_calls, info: calls.append(tools_calls),
        "log": lambda info: None,
        "claimed": claimed or (lambda text: False),
    }, calls


def _loop(replies, claimed=None):
    client = _Client(replies)
    hooks, calls = _hooks(claimed)
    loop = TurnLoop(client, [], [], hooks)
    return loop, client, calls


class TestStopAndRetry(unittest.TestCase):
    def test_plain_answer_stops_without_extra_round(self):
        loop, client, _ = _loop([{"content": "好"}])
        self.assertEqual(loop.run(), ("好", False))
        self.assertEqual(len(client.seen), 1)

    def test_claim_without_plan_gets_one_more_chance(self):
        """假提交：正文写了计划码却没调工具。补一句话，让它自己重来一次。"""
        loop, client, _ = _loop(
            [{"content": CLAIM},
             {"content": "我还没提交，先确认要移动哪几条。"}],
            claimed=lambda text: "gp-" in text)
        final, exhausted = loop.run()
        self.assertEqual(final, "我还没提交，先确认要移动哪几条。")
        self.assertFalse(exhausted)
        self.assertEqual(len(client.seen), 2)
        retry_rows = client.seen[1]
        self.assertEqual(retry_rows[-2]["role"], "assistant")
        self.assertIn("gp-abc", retry_rows[-2]["content"])
        self.assertEqual(retry_rows[-1]["role"], "system")
        self.assertIn("并没有调用 propose_plan", retry_rows[-1]["content"])

    def test_second_claim_is_not_retried_again(self):
        """只补一次：第二次还这么说是它自己的判断，再问会变成死循环。"""
        loop, client, _ = _loop([{"content": CLAIM}, {"content": CLAIM}],
                                claimed=lambda text: "gp-" in text)
        final, exhausted = loop.run()
        self.assertEqual(final, CLAIM)
        self.assertFalse(exhausted)
        self.assertEqual(len(client.seen), 2)

    def test_real_plan_does_not_trigger_retry(self):
        loop, client, _ = _loop([{"content": "计划已提交 gp-1"}],
                                claimed=lambda text: False)
        loop.run()
        self.assertEqual(len(client.seen), 1)


class TestToolRounds(unittest.TestCase):
    def test_tool_call_round_then_answer(self):
        loop, client, calls = _loop([
            {"content": "", "tool_calls": [{"id": "1", "name": "search_notes",
                                            "arguments": "{}"}]},
            {"content": "查完了"},
        ])
        self.assertEqual(loop.run(), ("查完了", False))
        self.assertEqual(len(calls), 1)
        self.assertEqual(client.seen[1][-1]["role"], "assistant")
        self.assertIn("tool_calls", client.seen[1][-1])

    def test_running_out_of_rounds_reports_exhausted(self):
        reply = {"content": "", "tool_calls": [{"id": "1", "name": "search_notes",
                                                "arguments": "{}"}]}
        loop, client, calls = _loop([dict(reply) for _ in range(10)])
        final, exhausted = loop.run()
        self.assertTrue(exhausted)
        self.assertEqual(final, "")
        self.assertEqual(len(calls), 10)

    def test_finish_asks_once_more_without_tools(self):
        loop, client, _ = _loop([{"content": "收口：查到 3 条"}])
        self.assertEqual(loop.finish("兜底"), "收口：查到 3 条")
        self.assertEqual(client.seen[0][-1]["role"], "system")

    def test_finish_falls_back_on_error(self):
        class _Boom:
            def chat(self, messages, tools):
                raise AppError("AI_FAIL", "模型挂了")

        loop = TurnLoop(_Boom(), [], [], _hooks()[0])
        self.assertEqual(loop.finish("兜底"), "兜底")

    def test_finish_falls_back_on_unexpected_network_error(self):
        """收口轮断线/协议异常不能把整条长任务打成「助手内部出错了」。"""
        class _Reset:
            def chat(self, messages, tools):
                raise ConnectionResetError("connection reset by peer")

        loop = TurnLoop(_Reset(), [], [], _hooks()[0])
        self.assertEqual(loop.finish("兜底"), "兜底")

    def test_finish_falls_back_on_malformed_reply(self):
        class _Odd:
            def chat(self, messages, tools):
                return "not-a-dict"

        loop = TurnLoop(_Odd(), [], [], _hooks()[0])
        self.assertEqual(loop.finish("兜底"), "兜底")

    def test_exhausted_long_task_finishes_with_fallback_not_internal(self):
        class _Exhausted:
            def __init__(self):
                self.calls = 0

            def chat(self, messages, tools):
                self.calls += 1
                if self.calls <= 10:
                    return {"content": "", "tool_calls": [{"id": "1", "name": "search_notes",
                                                           "arguments": "{}"}]}
                raise OSError("connection broke during finish")

        hooks, calls = _hooks()
        client = _Exhausted()
        loop = TurnLoop(client, [], [], hooks)
        final, exhausted = loop.run()
        self.assertTrue(exhausted)
        self.assertEqual(len(calls), 10)
        self.assertEqual(client.calls, 10)
        self.assertEqual(loop.finish("兜底"), "兜底")
        self.assertEqual(client.calls, 11)


if __name__ == "__main__":
    unittest.main()
