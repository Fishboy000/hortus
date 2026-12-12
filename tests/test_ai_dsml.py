"""DSML 工具标记救援：解析、剥除、白名单与整轮接线。"""

import json
import unittest

from app.core import dsml
from app.core.agent import GARDENER
from app.services.ai_service import AIService

M = "｜｜DSML｜｜"

SAMPLE = (
    f"<{M} calls>\n"
    f"<{M} invoke name=\"get_note\">\n"
    f"<{M} parameter name=\"id\" string=\"false\">1060</{M} parameter>\n"
    f"</{M} invoke>\n"
    f"</{M} calls>"
)


def _invoke(name, key, value, flag="false"):
    return (f"<{M} calls>\n<{M} invoke name=\"{name}\">\n"
            f"<{M} parameter name=\"{key}\" string=\"{flag}\">{value}</{M} parameter>\n"
            f"</{M} invoke>\n</{M} calls>")


class TestParse(unittest.TestCase):
    def test_user_sample_extracts_int_id(self):
        calls, cleaned = dsml.parse(SAMPLE)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["name"], "get_note")
        self.assertEqual(json.loads(calls[0]["arguments"]), {"id": 1060})
        self.assertEqual(cleaned, "")

    def test_multiple_invokes(self):
        text = _invoke("get_note", "id", "1060") + "\n" + _invoke("list_tree", "id", "1038")
        calls, _ = dsml.parse(text)
        self.assertEqual([c["name"] for c in calls], ["get_note", "list_tree"])
        self.assertEqual(json.loads(calls[1]["arguments"]), {"id": 1038})

    def test_surrounding_text_is_kept(self):
        text = "先查一下。\n" + SAMPLE + "\n查完再答。"
        calls, cleaned = dsml.parse(text)
        self.assertEqual(len(calls), 1)
        self.assertIn("先查一下。", cleaned)
        self.assertIn("查完再答。", cleaned)
        self.assertNotIn("DSML", cleaned)

    def test_ascii_bars(self):
        calls, cleaned = dsml.parse(SAMPLE.replace(M, "||DSML||"))
        self.assertEqual(json.loads(calls[0]["arguments"]), {"id": 1060})
        self.assertNotIn("DSML", cleaned)

    def test_string_true_keeps_text(self):
        calls, _ = dsml.parse(_invoke("append_content", "text", "1060", "true"))
        self.assertEqual(json.loads(calls[0]["arguments"]), {"text": "1060"})

    def test_missing_string_flag_is_text(self):
        text = (f"<{M} invoke name=\"get_note\"><{M} parameter name=\"id\">1060"
                f"</{M} parameter></{M} invoke>")
        calls, _ = dsml.parse(text)
        self.assertEqual(json.loads(calls[0]["arguments"]), {"id": "1060"})


class TestLanding(unittest.TestCase):
    def test_markup_becomes_tool_calls(self):
        reply = {"content": SAMPLE, "tool_calls": []}
        calls, final, stop = dsml.landing(reply, "")
        self.assertFalse(stop)
        self.assertEqual(reply["tool_calls"], calls)
        self.assertEqual(reply["content"], "")
        self.assertEqual(final, "")

    def test_unparsed_markup_is_stripped_and_reported(self):
        reply = {"content": f"部分内容\n<{M} invoke name=\"get_note\">\n<{M} parameter name=\"id\">1060"}
        calls, final, stop = dsml.landing(reply, "")
        self.assertEqual(calls, [])
        self.assertTrue(stop)
        self.assertIn("工具调用格式未被识别", final)
        self.assertNotIn("DSML", final)
        self.assertNotIn("DSML", reply["content"])
        self.assertNotIn("1060", final)          # 整块删除，参数值不能残留
        self.assertEqual(reply["content"], "部分内容")

    def test_unparsed_only_markup_falls_back_to_empty_notice(self):
        reply = {"content": f"<{M} invoke name=\"get_note\"><{M} parameter name=\"id\">1060"}
        calls, final, stop = dsml.landing(reply, "")
        self.assertEqual(calls, [])
        self.assertTrue(stop)
        self.assertEqual(reply["content"], "")
        self.assertEqual(final, dsml.EMPTY)

    def test_closed_but_broken_block_is_dropped_whole(self):
        text = (f"<{M} calls>\n<{M} invoke name=get_note>\n"
                f"<{M} parameter name=\"id\">1060\n</{M} invoke>\n</{M} calls>")
        calls, final, stop = dsml.landing({"content": text, "tool_calls": []}, "")
        self.assertEqual(calls, [])
        self.assertTrue(stop)
        self.assertEqual(final, dsml.EMPTY)
        self.assertNotIn("get_note", final)

    def test_empty_reply_is_an_error_not_success(self):
        calls, final, stop = dsml.landing({"content": "", "tool_calls": []}, "")
        self.assertEqual(calls, [])
        self.assertTrue(stop)
        self.assertIn("没有返回任何内容", final)

    def test_plain_text_ends_round(self):
        calls, final, stop = dsml.landing({"content": "查到了", "tool_calls": []}, "")
        self.assertEqual(calls, [])
        self.assertTrue(stop)
        self.assertEqual(final, "查到了")


class _Spy:
    repo = None

    def run_read_tool(self, *args, **kwargs):        # 白名单不过就不该走到这里
        raise AssertionError("不该执行")


class TestWhitelist(unittest.TestCase):
    def test_parsed_unknown_tool_is_rejected(self):
        calls, _, stop = dsml.landing(
            {"content": _invoke("delete_everything", "id", "1"), "tool_calls": []}, "")
        self.assertFalse(stop)
        service = AIService(None, None, _Spy(), None)
        job = {"plan": None, "read_calls": 0, "agent_id": "gardener",
               "seen_node_ids": set(), "seen_att_ids": set()}
        out = service._call_tool(
            {"job": job, "allowed": set(), "scope": {}, "profile": GARDENER}, calls[0])
        self.assertIn("白名单", out["error"])


class _Contents:
    def all_texts(self):
        return {}


class _NodeService:
    contents = _Contents()

    def get_stats(self):
        return {"nodes": 0, "contents": 0}


class _Attachments:
    def count_map(self):
        return {}


class _Repo:
    def all(self):
        return []


class _Gardener:
    repo = _Repo()
    node_service = _NodeService()
    attachments = _Attachments()

    def __init__(self):
        self.reads = []

    def resolve_scope(self, scope):
        return set(), "全库"

    def recent_plans(self, with_session: bool = False):
        return []

    def run_read_tool(self, name, args, allowed):
        self.reads.append((name, args))
        return {"id": args.get("id"), "text": "正文"}


class _Chat:
    def recent(self, *args, **kwargs):
        return []


class _Config:
    def credentials(self, defaults):
        return {"base_url": "http://x", "api_key": "k", "model": "m"}


class _Client:
    def __init__(self, replies):
        self.replies = list(replies)

    def chat(self, messages, tools=None):
        return self.replies.pop(0) if self.replies else {"content": "", "tool_calls": []}


class TestWiring(unittest.TestCase):
    def test_markup_runs_through_normal_tool_loop(self):
        gardener = _Gardener()
        service = AIService(_Config(), _Chat(), gardener, lambda creds, timeout: _Client([
            {"content": SAMPLE, "tool_calls": []},
            {"content": "查到了", "tool_calls": []}]))
        job = {"id": "j", "status": "running", "steps": [], "session": "s",
               "agent_id": "gardener", "text": "看看", "plan": None, "read_calls": 0,
               "seen_node_ids": set(), "seen_att_ids": set()}
        service._think(job, GARDENER, {})
        self.assertEqual(gardener.reads, [("get_note", {"id": 1060})])
        self.assertEqual(job["read_calls"], 1)
        self.assertEqual(job["result"]["text"], "查到了")


if __name__ == "__main__":
    unittest.main()
