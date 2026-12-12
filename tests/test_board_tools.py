"""白板只读工具（board_tools）：整形、摘要、四种模式与边界。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core import board_tools


def board(**patch):
    data = {
        "v": 1, "rev": "r1", "attId": "att_x", "name": "测试板", "nodeId": 1,
        "dirty": False, "readonly": False,
        "counts": {"cards": 6, "edges": 4, "directed": 2, "bidirectional": 1,
                   "undirected": 1, "dropped": 1, "dropped_nodes": 0, "broken": 1},
        "cards": [
            {"id": "n1", "type": "text", "label": "根节点", "text": "根节点正文",
             "resolved": "n/a", "deg": 4, "x": 0, "y": 0, "w": 200, "h": 80},
            {"id": "n2", "type": "text", "label": "子节点", "text": "子节点\n第二行",
             "resolved": "n/a", "deg": 2, "x": 300, "y": 0, "w": 200, "h": 80},
            {"id": "n3", "type": "file", "label": "乙.md", "ref": "甲/乙.md",
             "nodeId": 2, "resolved": "ok", "deg": 1, "x": 600, "y": 0, "w": 200, "h": 80},
            {"id": "n4", "type": "file", "label": "没有.md", "ref": "甲/没有.md",
             "resolved": "missing", "reason": "目标节点不在了", "deg": 1,
             "x": 900, "y": 0, "w": 200, "h": 80},
            {"id": "n6", "type": "text", "label": "孤立卡", "text": "孤立",
             "resolved": "n/a", "deg": 0, "x": 400, "y": 100, "w": 120, "h": 60},
            {"id": "g1", "type": "group", "label": "第一组", "resolved": "n/a",
             "deg": 0, "x": 0, "y": -50, "w": 800, "h": 200},
        ],
        "edges": [
            {"f": "n1", "t": "n2", "dir": "forward", "label": ""},
            {"f": "n2", "t": "n1", "dir": "both", "label": ""},
            {"f": "n1", "t": "n3", "dir": "none", "label": ""},
            {"f": "n1", "t": "n4", "dir": "forward", "label": "引用丢失"},
        ],
        "groups": [{"id": "g1", "label": "第一组", "ids": ["n1", "n2", "n3", "n6"],
                    "derived": True}],
    }
    data.update(patch)
    return board_tools.sanitize(data)


class SanitizeCase(unittest.TestCase):
    def test_reject_non_dict(self):
        self.assertIsNone(board_tools.sanitize(None))
        self.assertIsNone(board_tools.sanitize("board"))

    def test_drop_bad_records_and_recompute_deg(self):
        raw = {"cards": [{"id": "a"}, {"id": "b"}, {"bad": 1}, {"id": "a"}],
               "edges": [{"f": "a", "t": "zz"}, {"f": "a", "t": "b"},
                         {"f": "a", "t": "b", "dir": "sideways"}],
               "counts": {"dropped": 2}}
        b = board_tools.sanitize(raw)
        self.assertEqual([c["id"] for c in b["cards"]], ["a", "b", "a"])
        self.assertEqual(len(b["edges"]), 2)        # 端点不存在的被丢掉
        self.assertEqual(b["edges"][-1]["dir"], "forward")   # 非法方向回落
        self.assertEqual(b["deg"]["a"], 2)          # 重新数，不信前端传的
        self.assertEqual(b["dropped"], 2)

    def test_text_and_caps(self):
        raw = {"cards": [{"id": "x", "text": "字" * 500}], "counts": {}}
        b = board_tools.sanitize(raw)
        self.assertEqual(len(b["cards"][0]["text"]), 300)
        self.assertTrue(b["cards"][0]["text"].endswith("…"))

    def test_cards_capped(self):
        raw = {"cards": [{"id": f"c{i}"} for i in range(400)]}
        self.assertEqual(len(board_tools.sanitize(raw)["cards"]), 300)


class BriefCase(unittest.TestCase):
    def test_one_line_facts(self):
        line = board_tools.brief(board())
        self.assertIn("6 张卡", line)
        self.assertIn("4 条连线", line)
        self.assertIn("双向 1", line)
        self.assertIn("引用断了 1 张", line)
        self.assertIn("孤立", line)
        self.assertIn("读入时丢掉 1 条坏连线", line)
        self.assertIn("根节点", line)               # 连得最多
        self.assertNotIn("第二行", line)            # 不塞正文
        self.assertLessEqual(len(line), board_tools.MAX_BRIEF)

    def test_dirty_and_readonly_are_reported(self):
        line = board_tools.brief(board(dirty=True, readonly=True))
        self.assertIn("有未存盘改动", line)
        self.assertIn("只读模式", line)

    def test_empty_board(self):
        self.assertEqual(board_tools.brief(None), "")
        self.assertEqual(board_tools.brief({"cards": [], "edges": []}), "")


class RunCase(unittest.TestCase):
    def test_no_board(self):
        out = board_tools.run(None, {})
        self.assertIn("error", out)

    def test_outline_default(self):
        out = board_tools.run(board(), {})
        self.assertEqual(out["mode"], "outline")
        self.assertEqual(out["counts"]["cards"], 6)
        self.assertEqual(out["counts"]["dropped_edges"], 1)
        self.assertEqual(out["counts"]["broken"], 1)
        self.assertEqual(len(out["cards"]), 6)
        self.assertIsNone(out["next_offset"])
        self.assertEqual(out["pairs"][0]["from_label"], "根节点")
        self.assertIn("没有语义类型", out["note"])
        self.assertTrue(out["groups"][0]["derived"])

    def test_outline_paging(self):
        b = board()
        b["cards"] = b["cards"] * 20                   # 120 张，超过一页
        out = board_tools.run(b, {"limit": 50})
        self.assertEqual(len(out["cards"]), 50)
        self.assertEqual(out["total"], 120)
        self.assertEqual(out["next_offset"], 50)
        self.assertEqual(out["offset"], 0)

    def test_cards_mode(self):
        out = board_tools.run(board(), {"mode": "cards", "ids": ["n2", "n3", "zz"]})
        self.assertEqual(out["cards"][0]["text"], "子节点\n第二行")
        self.assertEqual(out["cards"][1]["ref"], "甲/乙.md")
        self.assertIn("error", out["cards"][2])

    def test_cards_max_five(self):
        b = board()
        out = board_tools.run(b, {"mode": "cards", "ids": ["n1", "n2", "n3", "n4", "n6", "g1"]})
        self.assertEqual(len(out["cards"]), 5)

    def test_links_mode(self):
        out = board_tools.run(board(), {"mode": "links", "id": "n1"})
        self.assertEqual(out["out_total"], 3)
        self.assertEqual(out["in_total"], 1)           # n2 → n1 双向
        self.assertEqual(out["out"][0]["label"], "子节点")
        self.assertIn("dir=forward", out["dir_note"])

    def test_links_unknown_id(self):
        out = board_tools.run(board(), {"mode": "links", "id": "zz"})
        self.assertIn("error", out)

    def test_refs_default_broken_only(self):
        out = board_tools.run(board(), {"mode": "refs"})
        self.assertEqual([r["id"] for r in out["items"]], ["n4"])
        self.assertEqual(out["items"][0]["reason"], "目标节点不在了")

    def test_refs_include_ok(self):
        out = board_tools.run(board(), {"mode": "refs", "broken_only": False})
        self.assertIn("n3", [r["id"] for r in out["items"]])

    def test_unknown_mode(self):
        out = board_tools.run(board(), {"mode": "nope"})
        self.assertIn("error", out)

    def test_scope_guard(self):
        b = board()                       # nodeId = 1
        self.assertIn("error", board_tools.run(b, {}, allowed={2, 3}))
        self.assertNotIn("error", board_tools.run(b, {}, allowed={1}))
        self.assertNotIn("error", board_tools.run(b, {}, allowed=None))
        orphan = board(nodeId=None)
        self.assertNotIn("error", board_tools.run(orphan, {}, allowed={2}))


class WiringCase(unittest.TestCase):
    def test_tool_declared_and_labelled(self):
        from app.core.agent import GARDENER, READ_TOOLS, TOOL_LABELS
        from app.core.ai_tools import tool_specs
        self.assertIn("board_read", READ_TOOLS)
        self.assertIn("board_read", TOOL_LABELS)
        names = [s["function"]["name"] for s in tool_specs(GARDENER)]
        self.assertIn("board_read", names)
        spec = next(s["function"] for s in tool_specs(GARDENER)
                    if s["function"]["name"] == "board_read")
        self.assertIn("dir", spec["description"])
        self.assertIn("不是连线", spec["description"])

    def test_state_block_carries_board_line(self):
        from app.core.ai_state import state_block
        self.assertNotIn("【当前白板】", state_block({"scope": "全库"}))
        text = state_block({"scope": "全库", "board": "白板「测试板」：6 张卡"})
        self.assertIn("【当前白板】", text)
        self.assertIn("测试板", text)


if __name__ == "__main__":
    unittest.main()
