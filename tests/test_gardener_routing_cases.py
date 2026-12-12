"""工具选择用例集回归：改声明 / 改工具名后必须同步用例，全程不调模型。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

from app.core.agent import GARDENER
from app.core.ai_tools import tool_specs

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import gardener_routing_cases as routing                     # noqa: E402


class TestRoutingCases(unittest.TestCase):
    def test_cases_match_live_tools(self):
        """改名忘了同步用例就在这里失败，不必等到评测跑出满屏 fail。"""
        self.assertEqual(routing.validate(tool_specs(GARDENER)), [])

    def test_validate_catches_stale_name(self):
        stale = {"id": "r99", "ask": "问一句", "expect": ("node_stats",), "forbid": ()}
        with mock.patch.object(routing, "CASES", (stale,)):
            issues = routing.validate(tool_specs(GARDENER))
        self.assertTrue(any("node_stats" in issue for issue in issues))

    def test_validate_catches_expect_forbid_overlap(self):
        case = {"id": "r99", "ask": "问一句", "expect": ("get_note",),
                "forbid": ("get_note",)}
        with mock.patch.object(routing, "CASES", (case,)):
            issues = routing.validate(tool_specs(GARDENER))
        self.assertTrue(any("期望与禁用" in issue for issue in issues))

    def test_check_requires_expected_tool(self):
        case = {"expect": ("library_stats",), "forbid": ("list_tree",)}
        status, reason = routing.check({"calls": [{"name": "list_tree"}]}, case)
        self.assertEqual(status, "fail")
        self.assertIn("library_stats", reason)

    def test_check_rejects_forbidden_tool(self):
        case = {"expect": ("read_attachment",), "forbid": ("list_attachments",)}
        record = {"calls": [{"name": "read_attachment"}, {"name": "list_attachments"}]}
        status, reason = routing.check(record, case)
        self.assertEqual(status, "fail")
        self.assertIn("不该用", reason)

    def test_check_passes(self):
        case = {"expect": ("library_stats",), "forbid": ("list_tree",)}
        status, reason = routing.check({"calls": [{"name": "library_stats"}]}, case)
        self.assertEqual(status, "pass")
        self.assertIn("library_stats", reason)


if __name__ == "__main__":
    unittest.main()
